"""Command line.

    --check-portals      reachability only, no parsing
    --dry-run            scrape, filter, print. Sends nothing.
    --run                full run, writes output files. Nothing is delivered:
                         the report is the files, and you download them.
    --capture PORTAL     fetch a portal's live pages, save them, report per-layer
                         row counts, quality, the winning layer, and the
                         structural selectors the page actually uses
    --self-test          run the pipeline over committed fixtures, never touching
                         real state
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import os
import sys
from datetime import date
from pathlib import Path

from .config import load_config
from .fetch import Fetcher, TransportError
from .models import LINK_TYPES
from .pipeline import run as run_pipeline, scope_summary
from .portals import HTML_PORTALS, REGISTRY
from .report import (write_app_json, write_docx, write_json, write_summary,
                     write_xlsx)
from .report.common import fmt_date, fmt_value, link_labels

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
LIVE_DIR = FIXTURE_DIR / "live"


def _build(cfg, name):
    from .classify import Classifier
    from .gate import CountryGate
    from .matching import CountryMatcher
    matcher = CountryMatcher(cfg.profile)
    gate = CountryGate(cfg.profile, matcher, Classifier(cfg.profile, matcher))
    return REGISTRY[name](cfg.portal_cfg(name), cfg.profile, Fetcher(), gate)


def check_portals(cfg) -> int:
    print("Portal reachability\n" + "-" * 60)
    failures = 0
    for name in cfg.enabled_portals:
        portal = _build(cfg, name)
        reason = portal.unavailable_reason()
        if reason:
            print(f"  {portal.label:<26} SKIPPED  {reason}")
            continue
        try:
            response = Fetcher().get(portal.url)
            state = "ok" if response.ok else f"HTTP {response.status}"
            failures += 0 if response.ok else 1
            print(f"  {portal.label:<26} {state:<8} {portal.url}")
        except TransportError as exc:
            failures += 1
            print(f"  {portal.label:<26} FAIL     {exc}  ({portal.url})")
    return 1 if failures else 0


def capture(cfg, name: str) -> int:
    """Fetch a portal's live pages and report what the cascade makes of them.

    `--capture all` walks every HTML portal, which is how a first pass over the
    whole set gets done in one command -- including from a phone, via the
    workflow, since the report is mirrored into the CI run summary.
    """
    targets = HTML_PORTALS if name == "all" else [name]
    if name != "all" and name not in REGISTRY:
        print(f"unknown portal '{name}'. Known: {', '.join(REGISTRY)}, or 'all'")
        return 2

    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def say(text: str = "") -> None:
        print(text)
        lines.append(text)

    failures = 0
    for target in targets:
        portal = _build(cfg, target)
        say(f"## {portal.label}  ({portal.url})")
        reason = portal.unavailable_reason()
        if reason:
            # Reported, not obeyed. A run skips such a portal; a capture is how
            # you find out what it needs, so it goes ahead with whatever pages
            # it can reach.
            say(f"  NOTE: {reason}")

        captured = portal.capture()
        if not captured:
            failures += 1
            say(f"  nothing captured: {getattr(portal, '_capture_error', 'no pages defined')}")
            say()
            continue

        for label, html, status, result in captured:
            path = LIVE_DIR / f"{target}-{label}.html"
            path.write_text(html or "", encoding="utf-8")
            say(f"  {label}: HTTP {status}, {len(html or '')} bytes -> {path.name}")
            if result is None:
                continue
            say("    layer results (quality >= 0.45 wins):")
            for attempt in result.attempts:
                note = f"  {attempt.note}" if attempt.note else ""
                say(f"      {attempt.layer:<15} rows={len(attempt.rows):<5} "
                    f"quality={attempt.quality:.2f}{note}")
            say(f"    winner: {result.layer} ({result.quality:.2f})")
            if result.diagnosis:
                failures += 1
                say(f"    diagnosis: {result.diagnosis}")
            for extra in _structure_lines(html):
                say(extra)
            # Every portal, not only UNGM. This printout is what identified
            # UNGM's country column and its 87-vs-15 row count, and it was
            # scoped to one portal while UNDP was reading 6 rows of 572 and
            # GTAI was reading its own navigation menu. The cost is a dozen
            # lines per captured page; the alternative is guessing at markup
            # that cannot be fetched from every environment this runs in.
            #
            # UNGM's dropdown page is skipped because it is a country list with
            # no notice rows -- there the printout would report on the filter
            # widget and mean nothing.
            if not (target == "ungm" and label == "dropdown"):
                row_selector = (getattr(portal, "selectors", None) or {}).get("row")
                for extra in _row_country_lines(html, row_selector):
                    say(extra)
            if target == "ungm":
                for extra in _ungm_country_lines(html):
                    say(extra)
        say()

    _write_step_summary("Capture report", lines)
    return 1 if failures else 0


def _write_step_summary(title: str, lines: list[str]) -> None:
    """Mirror a report into the GitHub Actions run page, when running there.

    This is what makes --capture usable without a terminal: the answer is on
    the run summary rather than buried in a log.
    """
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    with open(target, "a", encoding="utf-8") as fh:
        fh.write(f"# {title}\n\n```\n" + "\n".join(lines) + "\n```\n")


def _structure_lines(html: str) -> list[str]:
    """Report the selectors the page actually uses, derived structurally."""
    from bs4 import BeautifulSoup
    from collections import Counter
    soup = BeautifulSoup(html or "", "html.parser")
    counter: Counter = Counter()
    for element in soup.find_all(True):
        classes = element.get("class") or []
        for cls in classes:
            counter[f"{element.name}.{cls}"] += 1
    common = [f"{sel} x{n}" for sel, n in counter.most_common(12) if n >= 3]
    return ["    repeated selectors on this page: " + ", ".join(common)] if common else []


def _ungm_country_lines(html: str) -> list[str]:
    """Read the numeric country ids out of the live dropdown.

    UNGM uses its own ids, not ISO codes, and there is no table to derive one
    from -- this is the only way to learn the right value for config.yml.
    """
    from bs4 import BeautifulSoup
    from .portals.ungm import COUNTRY_SELECT_ID
    soup = BeautifulSoup(html or "", "html.parser")
    select = soup.find("select", id=COUNTRY_SELECT_ID) or soup.find("select",
                                                                    attrs={"name": COUNTRY_SELECT_ID})
    if not select:
        return [f"    {COUNTRY_SELECT_ID} not found on this page -- capture the notice page itself"]
    options = [(o.get("value"), o.get_text(strip=True)) for o in select.find_all("option")]
    out = [f"    {COUNTRY_SELECT_ID}: {len(options)} options"]
    for value, text in options:
        if "syria" in text.lower() or "syrian" in text.lower():
            out.append(f"      >>> set portals.ungm.country_id: {value}    ({text})")
    return out


def _row_country_lines(html: str, row_selector: str | None = None,
                       limit: int = 12) -> list[str]:
    """What country each returned row actually says, straight from the markup.

    THE QUESTION THIS ANSWERS. A search filtered by country and a search that
    ignored the filter both return HTTP 200 and a full page. Nothing else in a
    capture distinguishes them, so "the endpoint works" has been as far as this
    project could get. Reading the country out of the rows is what turns that
    into "the endpoint works AND it filtered".

    Deliberately independent of the extraction cascade. The cascade read 6 rows
    from a page holding 15, and a tally over what it managed to parse would
    inherit that gap and report on a biased sample. This walks the markup.

    Which column holds the country is not assumed. The last cell of a row is
    where UNGM puts it, but that is an observation about one portal on one day,
    so the first row's cells are printed in full alongside the tally -- if the
    guess is wrong, the printout says so immediately rather than the tally
    quietly counting the wrong column.
    """
    from bs4 import BeautifulSoup
    from collections import Counter

    soup = BeautifulSoup(html or "", "html.parser")
    # The portal's own pinned row selector when it has one. The fallback chain
    # below is UNGM's shape, and running it on another portal reports on
    # whatever happens to match -- UNDP's rows are anchors, and "tr" finds none
    # of them. A portal that has named its row is the authority on what a row is.
    rows = soup.select(row_selector) if row_selector else []
    if not rows:
        rows = (soup.select("div.tableRow") or soup.select("div.dataRow")
                or soup.select("tr"))
    if not rows:
        return ["    no row containers found -- cannot say what country the rows carry"]

    cells_per_row = []
    for row in rows:
        cells = [c.get_text(" ", strip=True) for c in row.select("div.tableCell, td, th")]
        if not any(cells):
            # Those class names are UNGM's and Bootstrap's. When neither is
            # present the row's own element children are the columns -- which is
            # how UNDP's vacanciesTable__cell divs get read without this having
            # to know that name, or the next portal's.
            cells = [c.get_text(" ", strip=True)
                     for c in row.find_all(recursive=False)]
        cells = [c for c in cells if c]
        if cells:
            cells_per_row.append(cells)
    if not cells_per_row:
        return [f"    {len(rows)} row container(s), but no cells inside them"]

    out = [f"    Rows in the markup: {len(cells_per_row)}"]

    # The evidence for the guess, before the guess is used.
    first = cells_per_row[0]
    out.append("    First row's cells, in order (the country column should be "
               "identifiable here):")
    for index, cell in enumerate(first):
        out.append(f"      [{index}] {cell[:70]}")

    tally: Counter = Counter(cells[-1] for cells in cells_per_row)
    out.append(f"    Last cell across all {len(cells_per_row)} rows:")
    for value, count in tally.most_common(limit):
        out.append(f"      {(value or '(blank)')[:40]:40} {count:5}")
    out.append("      (the request named one country; anything else here is the "
               "source's filter")
    out.append("       disagreeing with its own column, and decides whether "
               "dropping those rows is right)")
    return out


def _print_result(result, cfg) -> None:
    labels = link_labels(cfg.profile.get("name", ""))
    print("\n" + result.subject())
    print("-" * 78)
    for portal in result.portals:
        print("  " + portal.status_line)
    print("-" * 78)
    print(scope_summary(result))
    for key in LINK_TYPES:
        print(f"  {labels.get(key, key):<32} {result.counts.get(key, 0)}")
    print(f"  duplicates collapsed: {result.duplicates_collapsed} | "
          f"expired dropped: {result.expired_dropped}")
    if result.screening_error:
        print(f"  SCREENING ERROR: {result.screening_error}")
    for entry in result.screening_status:
        # Where the names came from, not only how many. A list published at
        # several addresses that reports a count alone cannot be checked: the
        # UK list spent months reporting "0 names" from a URL that had been
        # retired, and reading a stale mirror would look identical to reading
        # the live one.
        suffix = f" -- {entry['error']}" if entry.get("error") else ""
        origin = f" from {entry['source_url']}" if entry.get("source_url") else ""
        print(f"  {entry['list']}: fetched {entry['fetched']}, "
              f"{entry['names']} names{origin}{suffix}")
    print("-" * 78)
    for rank, tender in enumerate(result.tenders[:cfg.get("output.top_n", 10)], start=1):
        flag = "NEW " if tender.is_new else "    "
        print(f"{rank:>3}. {flag}[{tender.score:5.1f}] {tender.title[:64]}")
        print(f"         {tender.portal} | closes {fmt_date(tender.closing_date)} | "
              f"{fmt_value(tender)} | {tender.syria_link_type}")
    if not result.tenders:
        print("  (nothing in scope -- check portal health above before concluding it was quiet)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="syria-monitor")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--profile", default=None, metavar="COUNTRY",
                        help="country profile to run: a file in profiles/ "
                             "(syria, iraq, lebanon). Overrides config.yml's "
                             "`profile:`; everything else in the config file "
                             "still applies.")
    parser.add_argument("--check-portals", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--capture", metavar="PORTAL",
                        help=f"one of: {', '.join(HTML_PORTALS)}, or 'all' "
                             "(REST portals dump their payload)")
    parser.add_argument("--self-test", action="store_true",
                        help="pipeline over committed fixtures; never touches real state")
    parser.add_argument("--portal", action="append",
                        help="limit the run to these portals (repeatable)")
    # TRI-STATE ON PURPOSE. None means "whatever config says", which is how a
    # scheduled run keeps behaving as config.yml documents; --new-only and
    # --no-new-only are an explicit override from a caller that has been asked
    # for one, which is what the app's "scope" control sends.
    parser.add_argument("--new-only", action=argparse.BooleanOptionalAction,
                        default=None,
                        help="report only tenders never seen before "
                             "(default: state.new_only from the config)")
    args = parser.parse_args(argv)

    cfg = load_config(args.config, profile=args.profile)

    # --capture validates its portal on line 73 and this did not, which was
    # survivable while --portal came from someone typing a command they had
    # just read the registry for. It now also carries a free-text box in the
    # Android app's Run screen, and run() skips an unknown name with `continue`
    # -- so "ungn" would have produced a clean run over no portals at all and
    # reported "0 opportunities, all portals OK". Refusing here is the
    # difference between a typo and a silent empty report.
    unknown = [name for name in (args.portal or []) if name not in REGISTRY]
    if unknown:
        print(f"unknown portal(s): {', '.join(unknown)}. "
              f"Known: {', '.join(REGISTRY)}", file=sys.stderr)
        return 2

    if args.check_portals:
        return check_portals(cfg)
    if args.capture:
        return capture(cfg, args.capture)
    if args.self_test:
        from .selftest import self_test
        return self_test(cfg)
    if not (args.dry_run or args.run):
        parser.print_help()
        return 0

    from .screening import Screener
    from .state import SeenStore

    screener = None
    if cfg.get("screening.enabled", True):
        screener = Screener(Path(cfg.get("screening.cache_dir", ".cache/sanctions")),
                            fetcher=Fetcher(), max_age_days=cfg.get("screening.max_age_days", 7))
    store = SeenStore(cfg.db_path, read_only=args.dry_run)

    result = run_pipeline(cfg, screener=screener, store=store, portals=args.portal)

    # WHAT GETS REPORTED IS NOT ALWAYS WHAT GETS RECORDED.
    #
    # `reported` is a filtered view for the documents; `result` stays whole for
    # store.record below. Recording the filtered list instead would stop
    # refreshing last_seen on everything that was already known, so a new-only
    # run would quietly rot the state it depends on -- and the next full run
    # would be the one that looked wrong.
    #
    # Every count in the writers derives from result.tenders and result.portals,
    # so replacing the one field is enough for the whole document to agree with
    # itself. The per-portal `count` in the health table is deliberately left
    # alone: that column answers "what did this portal return", not "how many of
    # its rows reached the report".
    new_only = (args.new_only if args.new_only is not None
                else bool(cfg.get("state.new_only", False)))
    reported = replace(result, tenders=result.new_tenders) if new_only else result

    _print_result(reported, cfg)

    if args.dry_run:
        print("\nDRY RUN -- nothing written, nothing sent, seen-database untouched.")
        return 0

    out_dir = cfg.output_dir
    stamp = date.today().isoformat()
    # The country that ran, not the one this monitor was first written for.
    # An Iraq run writing syria-tenders-*.docx is a file nobody can trust at
    # a glance, and three countries' runs would overwrite each other in a
    # shared output directory.
    slug = cfg.profile.get("key", "tenders")
    top_n = cfg.get("output.top_n", 10)
    formats = cfg.get("output.formats", ["docx", "xlsx"])
    written = []
    if "docx" in formats:
        written.append(write_docx(reported, out_dir / f"{slug}-tenders-{stamp}.docx", top_n))
    if "xlsx" in formats:
        written.append(write_xlsx(reported, out_dir / f"{slug}-tenders-{stamp}.xlsx"))
    if "json" in formats:
        written.append(write_json(reported, out_dir / f"{slug}-tenders-{stamp}.json", cfg.profile))

    # ALWAYS WRITTEN, and not one of the optional formats. This is the only way
    # the Android app can read a run: GitHub's REST API does not expose a job's
    # step summary, so the markdown on the run page is unreachable from a
    # client, and the app downloads this from the artifact instead. Making it
    # depend on an output.formats entry would mean a config edit could take the
    # phone offline with nothing saying why.
    #
    # A SECOND FILE RATHER THAN A CHANGE TO THE FIRST. json_writer's document is
    # this project's own dump -- everything the run knew, for diagnosing it --
    # and the app's contract is a different shape with a schema the app
    # enforces. Reshaping ours to match would lose the diagnostic detail; the
    # two answer different questions and there is no cost to writing both.
    written.append(write_app_json(
        reported, out_dir / f"{slug}-tenders-{stamp}-app.json", cfg.profile,
        new_only=new_only))

    # Always written, whatever the formats: it is what carries portal health to
    # somewhere a person sees without opening a document.
    summary = write_summary(reported, out_dir / f"{slug}-tenders-{stamp}-summary.md", top_n)
    written.append(summary)

    store.record(result.tenders)

    print("\nFiles written to " + str(out_dir.resolve()) + ":")
    for path in written:
        print(f"  {path.name}  ({path.stat().st_size:,} bytes)")

    # In GitHub Actions the summary also goes to the run page, so a scheduled
    # run's health is visible in the run list without downloading anything.
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as fh:
            fh.write(summary.read_text(encoding="utf-8") + "\n")
        print("  (summary also appended to the workflow run page)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
