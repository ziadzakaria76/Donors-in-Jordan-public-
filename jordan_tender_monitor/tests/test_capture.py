"""
Capture tests.

--capture is how an unverified selector hint gets confirmed against a live page
in one command, so two properties matter:

  1. It works for EVERY HTML portal, including the ones with custom fetch logic.
     A portal with a bespoke fetcher is exactly the one most easily left out of
     a diagnostic by accident, and it is the one that most needs the diagnostic.

  2. It fails HONESTLY when a source is unreachable -- reporting the failure
     rather than an empty success, which would read as "this portal has no
     Jordan notices".

No network is used: the fetcher is replaced with one that serves fixtures or
raises.
"""

from __future__ import annotations

import io
from pathlib import Path

from jordan_tender_monitor import config, portal_config, portals
from jordan_tender_monitor.portals import base, harvester
from jordan_tender_monitor.portals.base import PortalError
from jordan_tender_monitor.portals.harvester import HtmlSpec

from .harness import check, check_eq

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _serve(name: str):
    html = io.open(FIXTURES / name, encoding="utf-8").read()
    return lambda url: html


def _unreachable(reason: str = "transport error - ConnectionError (host blocked)"):
    def fetcher(url):
        raise PortalError(reason, url)
    return fetcher


# ---------------------------------------------------------------------------


def test_every_html_portal_is_capturable():
    html_keys = set(portals.html_portals())
    # Two subset checks, not one frozen set of nine. --capture is the only
    # command that shows whether a portal's selectors still match the live
    # page, so a portal that lands without capture() is one nobody can
    # diagnose -- and every portal added from the phone app lands as data
    # alone, which is exactly the kind that needs it.
    data_only = {p.key for p in portal_config.REGISTRY.portals if p.data_only}
    undiagnosable = sorted(data_only - html_keys)
    check(not undiagnosable,
          "capture: every data-only portal exposes capture()",
          f"no capture(): {undiagnosable}")

    # And none of the nine that shipped may quietly lose it.
    shipped = {"ungm", "ebrd", "eib", "giz", "kfw", "isdb", "sfd", "adfd", "jica"}
    missing = sorted(shipped - html_keys)
    check(not missing,
          "capture: the nine original HTML portals are still capturable",
          f"no longer capturable: {missing}")

    for key, module in portals.html_portals().items():
        check(callable(getattr(module, "capture", None)),
              f"capture: {key} has a callable capture()")
        check(hasattr(module, "SPEC"), f"capture: {key} declares a SPEC")
        check(bool(module.SPEC.urls), f"capture: {key} declares at least one URL")


def test_ungm_with_custom_fetcher_is_included():
    """UNGM renders its listing in a browser rather than fetching a page.

    A capture command built only around plain GETs would silently omit it --
    and UNGM is the richest Jordan source, so omitting it would matter most.
    """
    from jordan_tender_monitor.portals import ungm

    check("ungm" in portals.html_portals(),
          "capture: UNGM is capturable despite its custom fetcher")
    check(ungm.SPEC.fetcher is not None, "capture: UNGM does have a custom fetcher")

    spec = HtmlSpec(key="ungm", urls=[ungm.LISTING], selectors=ungm.SPEC.selectors,
                    anchor_hint=ungm.SPEC.anchor_hint,
                    fetcher=_serve("nextjs_json.html"))
    results = harvester.capture(spec)
    check_eq(len(results), 1, "capture: the custom-fetcher portal returns a result")
    url, html, layers = results[0]
    check(bool(html), "capture: content came back through the custom fetcher")
    check(any(layer.rows for layer in layers), "capture: layers found rows")


def test_capture_reports_every_layer():
    spec = HtmlSpec(key="test", urls=["https://e.org/list"],
                    selectors=[".views-row"], fetcher=_serve("drupal_views.html"))
    results = harvester.capture(spec)
    url, html, layers = results[0]

    names = [layer.layer for layer in layers]
    for expected in ("feed", "embedded-json", "selectors", "table",
                     "structural", "anchor-pattern"):
        check(expected in names, f"capture: the {expected} layer is reported")

    winners = [layer for layer in layers
               if layer.rows and layer.quality >= 0.36]
    check(winners, "capture: at least one layer clears the gate")
    check(any(layer.quality > 0 for layer in layers),
          "capture: per-layer quality scores are reported")
    check(any(len(layer.rows) > 0 for layer in layers),
          "capture: per-layer row counts are reported")


def test_capture_fails_honestly_when_unreachable():
    spec = HtmlSpec(key="test", urls=["https://blocked.example/list"],
                    fetcher=_unreachable())
    results = harvester.capture(spec)
    check_eq(len(results), 1, "capture: an unreachable source still returns a result")
    url, html, layers = results[0]
    check_eq(html, "", "capture: no content is invented")
    check_eq(layers[0].layer, "error", "capture: the result is marked as an error")
    check("transport error" in layers[0].note,
          "capture: the diagnosed reason is carried through")
    check(not layers[0].rows, "capture: no rows are reported for a failed fetch")


def test_capture_distinguishes_bot_wall_from_layout_change():
    wall = harvester.capture(HtmlSpec(key="t", urls=["https://e.org/x"],
                                      fetcher=_serve("cloudflare_wall.html")))
    _, html, layers = wall[0]
    from jordan_tender_monitor.portals.htmlkit import diagnose
    check("bot wall" in diagnose(html, []),
          "capture: a bot wall is diagnosed as a bot wall")

    shell = harvester.capture(HtmlSpec(key="t", urls=["https://e.org/x"],
                                       fetcher=_serve("js_shell.html")))
    _, html2, _ = shell[0]
    check("JavaScript shell" in diagnose(html2, []),
          "capture: a JS shell is diagnosed distinctly")


def test_harvest_tolerates_one_failing_source():
    """Several portals publish across two sites; one failing must not kill both."""
    calls = {"n": 0}
    good = io.open(FIXTURES / "drupal_views.html", encoding="utf-8").read()

    def flaky(url):
        calls["n"] += 1
        if "broken" in url:
            raise PortalError("HTTP 404 - the URL has moved", url)
        return good

    spec = HtmlSpec(key="ebrd", urls=["https://broken.example/a",
                                      "https://good.example/b"],
                    selectors=[".views-row"], fetcher=flaky,
                    filter_to_jordan=True)
    original = config.FOLLOW_PAGINATION
    try:
        config.FOLLOW_PAGINATION = False
        records = harvester.harvest(spec)
    finally:
        config.FOLLOW_PAGINATION = original

    check(records, "harvest: the working source still produces records")
    check(calls["n"] >= 2, "harvest: both sources were attempted")


def test_harvest_raises_when_every_source_fails():
    spec = HtmlSpec(key="ebrd", urls=["https://a.example", "https://b.example"],
                    fetcher=_unreachable("HTTP 403 - blocked"))
    try:
        harvester.harvest(spec)
        check(False, "harvest: a fully failed portal must raise")
    except PortalError as exc:
        check(True, "harvest: a fully failed portal raises PortalError")
        check("403" in exc.reason, "harvest: the diagnosed reason is preserved")
        check(exc.url, "harvest: the URL to check by hand is carried")


def test_one_failing_portal_never_aborts_the_run():
    """The core resilience requirement, tested at the orchestrator level.

    harvest() tolerating a bad source URL is not the same guarantee: this is
    about one portal module blowing up without taking the other twelve with it,
    including when it raises something nobody anticipated.
    """
    from jordan_tender_monitor import portals as registry
    from jordan_tender_monitor.agents import scraper

    class _Good:
        @staticmethod
        def fetch_tenders():
            return [base.build_record(portal="worldbank",
                                      title="Advisory Services, Jordan",
                                      url="https://e.org/ok")]

    class _Diagnosed:
        @staticmethod
        def fetch_tenders():
            raise PortalError("bot wall (Cloudflare/Incapsula)", "https://e.org/wall")

    class _Unconfigured:
        @staticmethod
        def fetch_tenders():
            raise PortalError("not configured - no SAM_API_KEY in .env",
                              "https://api.sam.gov/x")

    class _Exploding:
        @staticmethod
        def fetch_tenders():
            raise ZeroDivisionError("something nobody anticipated")

    original_modules = dict(registry.MODULES)
    original_enabled = dict(config.ENABLED_PORTALS)
    try:
        registry.MODULES.clear()
        registry.MODULES.update({"worldbank": _Good, "ebrd": _Diagnosed,
                                 "samgov": _Unconfigured, "eib": _Exploding})
        config.ENABLED_PORTALS.clear()
        config.ENABLED_PORTALS.update({k: True for k in registry.MODULES})

        result = scraper.scrape()
    finally:
        registry.MODULES.clear()
        registry.MODULES.update(original_modules)
        config.ENABLED_PORTALS.clear()
        config.ENABLED_PORTALS.update(original_enabled)

    check_eq(len(result.health), 4, "scraper: every portal is reported on")
    check_eq(len(result.records), 1,
             "scraper: the healthy portal's records survive its neighbours failing")

    by_key = {h.key: h for h in result.health}
    check_eq(by_key["worldbank"].status, "ok", "scraper: the good portal is ok")
    check_eq(by_key["ebrd"].status, "unavailable",
             "scraper: a diagnosed failure is unavailable")
    check_eq(by_key["samgov"].status, "unconfigured",
             "scraper: a missing API key is unconfigured, NOT unavailable")
    check_eq(by_key["eib"].status, "unavailable",
             "scraper: an unexpected exception is caught, not propagated")
    check("ZeroDivisionError" in by_key["eib"].reason,
          "scraper: and the exception type is reported so it can be debugged")
    check(by_key["ebrd"].urls, "scraper: the URL to check by hand is carried")
    check(not by_key["samgov"].broken,
          "scraper: unconfigured does not count towards 'broken'")
    check(not result.all_broken,
          "scraper: a run with one healthy portal is not a total failure")


def test_all_broken_is_detected_for_the_subject_line():
    """Total failure must be distinguishable, since the subject depends on it."""
    from jordan_tender_monitor.agents.scraper import ScrapeResult
    from jordan_tender_monitor import fixtures as fx

    partial = ScrapeResult(records=[], health=fx.sample_health())
    total = ScrapeResult(records=[], health=fx.all_broken_health())
    check(not partial.all_broken, "scraper: a partial outage is not total failure")
    check(total.all_broken, "scraper: a total outage is detected")
    check(all(h.status == "unconfigured" or h.broken for h in total.health),
          "scraper: every non-unconfigured portal is marked broken")


def test_portal_registry_is_complete():
    # Every portal the file declares, not a frozen count: the file is written
    # by the phone app over the GitHub API, so its length is data.
    check_eq(sorted(portals.MODULES), sorted(portal_config.REGISTRY.keys),
             "registry: every portal in the file is registered")
    for key, module in portals.MODULES.items():
        check(callable(getattr(module, "fetch_tenders", None)),
              f"registry: {key} exposes fetch_tenders()")
        check(key in config.PORTAL_NAMES, f"registry: {key} has a display name")
        check(key in config.PORTAL_TIERS, f"registry: {key} has a reliability tier")
        check(bool(portals.source_urls(key)), f"registry: {key} declares source URLs")


def test_kfw_points_at_gtai_not_kfw_de():
    """KfW does not publish notices on its own site -- GTAI does.

    Pointing at kfw.de makes this portal report 'unavailable' forever while
    looking like an honest failure.
    """
    urls = " ".join(portals.source_urls("kfw"))
    check("gtai.de" in urls, "kfw: the source is gtai.de")
    check("kfw.de" not in urls, "kfw: kfw.de is NOT used as a tender source")


def test_jica_uses_the_restructured_url():
    """The old URL returned HTTP 404 on every live run.

    JICA moved country pages from /<country>/english/office/others/... to
    /english/overseas/<country>/others/..., confirmed by the live Indonesia
    procurement page and the live Jordan office index. Both spellings are kept
    because the old scheme still answers for several country offices, and
    harvest() tolerates one source failing when another works.
    """
    urls = portals.source_urls("jica")
    check(any("/english/overseas/jordan/" in u for u in urls),
          "jica: the restructured URL is a source", f"got {urls}")
    check_eq(urls[0], "https://www.jica.go.jp/english/overseas/jordan/others/procurement.html",
             "jica: and it is tried first")
    check(any("/jordan/english/office/" in u for u in urls),
          "jica: the pre-migration URL is kept as a second source")

    # An index page is not a listing. The office index was added as a fallback
    # because it exists and returns 200, and it put two phantom tenders in the
    # report -- "Message from the Chief Representative" and "Related
    # Information", the page's own section headings. A clean 404 became
    # navigation dressed as opportunities.
    check(all(u.endswith("procurement.html") for u in urls),
          "jica: every source is a procurement page, not an index", f"got {urls}")


def test_jica_reports_no_listing_rather_than_failing():
    """JICA Jordan publishes nothing; that is a fact, not a fault.

    Reporting it as UNAVAILABLE puts a permanent red line in every report,
    which teaches the reader to ignore the status table -- and the status table
    is the alarm.

    This used to be a hand-written wrapper in portals/jica.py. It is now the
    `no_listing_reason` field, so the same guarantee is available to any portal
    -- including one added from the phone -- and is exercised here through the
    real entry rather than a stand-in.
    """
    portal = portal_config.get("jica")
    check(bool(portal and portal.no_listing_reason),
          "jica: portals.json states why this source has no listing")

    spec = harvester.spec_for("jica",
                              fetcher=_unreachable("HTTP 404 - the URL has moved"))
    try:
        harvester.harvest(spec)
        check(False, "jica: a total failure must still raise")
    except PortalError as exc:
        check(exc.reason.startswith("no listing published"),
              "jica: the reason is classified as no-listing, not a failure",
              f"got {exc.reason!r}")
        check("404" in exc.reason,
              "jica: and the underlying detail is preserved, so a genuine "
              "change is still visible")
        check("procurement page" in exc.reason,
              "jica: the file's explanation reaches the status table")

    # And the scraper classifies it apart from broken.
    from jordan_tender_monitor.agents.scraper import PortalHealth
    health = PortalHealth(key="jica", name="JICA", tier=3, status="no listing")
    check(not health.broken, "jica: a no-listing portal does not count as broken")


def test_adfd_points_at_the_tenders_page_not_only_the_news_page():
    """The module used to assert ADFD had no procurement database. It has one.

    That claim was a confident comment explaining away an empty result, and it
    pointed the scraper at the news page, which reported 'layout change' on
    every run -- a wrong URL wearing the costume of a scraper bug.
    """
    urls = portals.source_urls("adfd")
    check(any(u.endswith("/en/what-we-do/tenders") for u in urls),
          "adfd: the tenders page is a source", f"got {urls}")
    check(urls[0].endswith("/en/what-we-do/tenders"),
          "adfd: and it is tried before the news page")
    check(any("news" in u for u in urls),
          "adfd: news is kept as a genuine secondary source")

    # The .aspx paths search engines still index are legacy. --capture showed
    # Procurementtenders.aspx answering 200 with nothing but chrome -- the row
    # anatomy was the "Who we are" menu -- so keeping it would mean a permanent
    # failure line on a portal that works.
    check(not any(".aspx" in u for u in urls),
          "adfd: the legacy .aspx paths are gone", f"got {urls}")

    spec = portals.MODULES["adfd"].SPEC
    check(spec.fetcher is None,
          "adfd: no headless browser -- rendering was tried and changed nothing")
    check(spec.anchor_hint != "/News/",
          "adfd: the anchor hint no longer excludes every tender link")

    portal = portal_config.get("adfd")
    text = f"{portal.notes} {portal.no_listing_reason}"
    check("has NO procurement database" not in text,
          "adfd: the claim that contradicted the live site is gone")


def test_adfd_reports_no_listing_rather_than_failing():
    """Four URLs, plain and rendered, all carry chrome and no listing.

    That is a fact about ADFD -- it finances projects, and tenders for
    ADFD-financed work are issued by the beneficiary government -- not a broken
    scraper. A permanent red line in the status table teaches the reader to
    stop looking at it.
    """
    spec = harvester.spec_for(
        "adfd", fetcher=_unreachable("layout change - the page loaded but no "
                                     "layer found a listing"))
    try:
        harvester.harvest(spec)
        check(False, "adfd: a total failure must still raise")
    except PortalError as exc:
        check(exc.reason.startswith("no listing published"),
              "adfd: classified as no-listing, not as a failure",
              f"got {exc.reason!r}")
        check("layout change" in exc.reason,
              "adfd: the underlying detail survives, so a genuine change "
              "is still visible")
        check("beneficiary government" in exc.reason,
              "adfd: with the file's explanation of why it is empty")


def test_politeness_delay_is_enforced_per_host():
    """Two seconds between requests to the same host, and it must actually wait.

    Locked down by a test because the temptation to shave this to speed up a
    run is real, and getting the IP blocked costs far more time than it saves.
    """
    check(config.POLITE_DELAY_SECONDS >= 2.0,
          "politeness: the configured gap is at least 2 seconds",
          f"got {config.POLITE_DELAY_SECONDS}")
    check(config.MAX_RETRIES >= 3, "politeness: at least three retry attempts")
    check("Mozilla" in config.USER_AGENT, "politeness: a realistic User-Agent is set")

    slept: list[float] = []
    original_sleep = base.time.sleep
    original_last = dict(base._last_request)
    try:
        base.time.sleep = lambda s: slept.append(s)
        base._last_request.clear()
        base._wait_for_host("https://politeness.example/a")   # first: no wait
        base._wait_for_host("https://politeness.example/b")   # same host: waits
        base._wait_for_host("https://other.example/c")        # different host
    finally:
        base.time.sleep = original_sleep
        base._last_request.clear()
        base._last_request.update(original_last)

    check_eq(len(slept), 1, "politeness: exactly one wait, on the repeated host")
    if slept:
        check(slept[0] > 0, "politeness: the wait is a real delay")
        check(slept[0] <= config.POLITE_DELAY_SECONDS,
              "politeness: and no longer than the configured gap")


def test_retry_uses_exponential_backoff():
    attempts = {"n": 0}

    import requests

    @base.retry(stop=base.stop_after_attempt(3),
                wait=base.wait_exponential(multiplier=0.001, min=0.001, max=0.002),
                retry=base.retry_if_exception_type(requests.RequestException),
                reraise=True)
    def always_fails():
        attempts["n"] += 1
        raise requests.ConnectionError("simulated")

    try:
        always_fails()
    except requests.ConnectionError:
        pass
    check_eq(attempts["n"], 3, "retry: three attempts before giving up")


TESTS = [
    test_politeness_delay_is_enforced_per_host,
    test_retry_uses_exponential_backoff,
    test_every_html_portal_is_capturable,
    test_ungm_with_custom_fetcher_is_included,
    test_capture_reports_every_layer,
    test_capture_fails_honestly_when_unreachable,
    test_capture_distinguishes_bot_wall_from_layout_change,
    test_harvest_tolerates_one_failing_source,
    test_harvest_raises_when_every_source_fails,
    test_one_failing_portal_never_aborts_the_run,
    test_all_broken_is_detected_for_the_subject_line,
    test_portal_registry_is_complete,
    test_kfw_points_at_gtai_not_kfw_de,
    test_jica_uses_the_restructured_url,
    test_jica_reports_no_listing_rather_than_failing,
    test_adfd_points_at_the_tenders_page_not_only_the_news_page,
    test_adfd_reports_no_listing_rather_than_failing,
]
