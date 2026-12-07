# Syria Tender Intelligence Monitor

Monitors donor and IFI procurement portals for Syria-related consulting
opportunities, classifies them by delivery location, screens named parties
against sanctions lists, and writes a ranked report you download as Word,
Excel and JSON.

Country-specific data lives in `profiles/syria.yml`. The code takes a profile as
an argument and hard-codes no country, so a second country is a second YAML
file, not a refactor.

This is one of three unrelated projects in this repository (see the [root
README](../README.md)); it shares no code with either of the others. **Every
path and command below is relative to `syria_tender_monitor/`** -- start with
`cd syria_tender_monitor`. The one exception is the two GitHub workflows, which
have to sit at the repository root because that is the only place GitHub reads
them from.

---

## What is verified, and what is not

**Read this before trusting any output.** The environment this was built in
could not reach a single portal: every donor site, every API and every sanctions
list returned `403` at the network proxy, as did `example.com`. That is a policy
denial, not a bug to work around.

### Verified against the live web
**One fact, not one scraper.** On 2026-08-29 a `--capture ungm` run on GitHub
Actions reached <https://www.ungm.org/Public/Notice> (HTTP 200, 142061 bytes)
and read UNGM's numeric country id for Syria off the live `selNoticeCountry`
dropdown: **2490**, one of 234 options. That value is now in `config.yml`.

Nothing else. No scraper in this repository has parsed a real notice listing,
and that capture proved nothing about extraction -- the rows it scored were the
dropdown page's own markup. Nobody should read "the tests pass", or that one
HTTP 200, as "the scrapers work".

### Verified offline, against committed fixtures
- Country matching, including every documented trap (`Assyrian`, `Syriac`,
  `Assyrien`, `Damascus, MD`, the `سوري` stem, `.sy` vs `ministry.system`).
- Delivery-location classification into the four categories.
- The tri-state country gate, including the Blantyre regression and its
  counterpart.
- Date parsing: the ISO `T` guard across every ambiguous month/day pair, the
  UNGM countdown, German/French/Levantine and Gulf Arabic dates.
- Value parsing: European formats, magnitude words, implausible values, and the
  SYP redenomination flags.
- The extraction cascade against Drupal views, Bootstrap cards, header tables
  (including the unclosed `<td>`), Next.js JSON, site-level JSON-LD, RSS, RTL
  Arabic, a Cloudflare wall, a JavaScript shell and an over-broad selector.
- Report writers: Arabic through JSON and Excel, real RTL through Word, and a
  zero-row workbook.
- Sanctions screening logic against synthetic lists.

### Verified against live pages, and what that did and did not settle
This section used to say no scraper had ever run against a live page. That
stopped being true on 30 August 2026, and the daily schedule has delivered since
31 August. Nine of the ten portals were reached and parsed on that run:

| Portal | Live result, 31 August 2026 |
| --- | --- |
| UNGM | 85 rows read, 85 kept |
| UNDP | 551 read, 8 kept |
| World Bank | 14 read, 8 kept |
| EU TED | 500 read, 0 kept |
| UK Find a Tender | 500 read, 0 kept |
| IsDB | 50 read, 0 kept |
| GIZ | 20 read, 0 kept |
| SRTF | 11 read, 0 kept |
| GTAI (KfW) | 6 read, 0 kept |
| SAM.gov | **skipped** — no API key, so still never exercised |

**Reaching a page is not reading it correctly, and three of these are known to
be wrong.** GIZ returns 20 rows where the site itself states 211, so most of it
is missing. GTAI's extraction picks up the site navigation rather than notices.
And most of UNGM's contribution reaches the report on a country this code
*inferred* from a "Multiple destinations" label rather than one UNGM published —
those rows now carry a `country_inferred:` flag and are counted on the health
line. A live run proves reachability and shape; it does not prove completeness,
and for these three it actively disproves it.

- **UNGM and UNDP now pin CSS selectors.** The paragraph that used to stand here
  said none were shipped, on the reasoning that a guess matching navigation is
  worse than none. That reasoning still holds, but on the live pages the
  class-independent cascade picked the wrong row group — 87 deadline cells
  rather than the notice rows, keeping nothing — and pinning the real selectors
  is what fixed it. Treat them as load-bearing.
- **The remaining URLs are exercised, not audited.** A portal reading 0 rows may
  be correct, or may be failing silently. `--capture PORTAL` shows what a page
  contains and what the cascade makes of it; that is still how to tell the two
  apart.
- **UNGM's search POST body works.** It shipped as a skeleton to be replaced
  from a network trace; the live runs paginate it correctly on a measured
  stride, so it no longer needs replacing — but it is one endpoint's
  undocumented shape, and a change on their side would break it silently.
- **Every institutional fact** in the code comments: World Bank re-engagement
  and its 2026 projects, IsDB membership restoration (March 2025), EBRD and EIB
  status, the sanctions timeline (EO 14312, the Caesar repeal, EU/UK easing),
  and the SYP redenomination date. These were current when written and must be
  re-checked; several sit at or beyond the knowledge cutoff of the model that
  wrote them.

---

## First run

```bash
cd syria_tender_monitor       # every path below is relative to here
pip install -r requirements-dev.txt
cp .env.example .env          # fill in; .env is gitignored and must stay that way

python -m pytest tests/ -q                 # offline, no credentials needed
python -m pyflakes src/ tests/

PYTHONPATH=src python -m syria_monitor.cli --check-portals
PYTHONPATH=src python -m syria_monitor.cli --dry-run     # scrapes, prints, sends nothing
```

### Then do this, before expecting UNGM to work

UNGM is the richest single Syria source, and half of what it needs is now done.

**Done:** the numeric country id. UNGM does not use ISO codes, the value cannot
be derived, and a wrong one returns nothing silently -- so the portal refused to
run until it was read off the live dropdown. It has been: `country_id: 2490`
(Syrian Arab Republic), from a `--capture ungm` run on 2026-08-29. Re-run the
capture and compare if UNGM ever starts returning nothing; UNGM owns these ids
and can renumber them.

```bash
PYTHONPATH=src python -m syria_monitor.cli --capture ungm
#   ... selNoticeCountry: 234 options
#   >>> set portals.ungm.country_id: 2490    (Syrian Arab Republic)
```

**Still to do:** the search request body. `search_body()` in
`src/syria_monitor/portals/ungm.py` is a documented skeleton, not a real
payload. Open devtools on <https://www.ungm.org/Public/Notice>, run a search,
and copy the request payload of the POST to `/Public/Notice/Search` in field for
field. Do not reconstruct it from documentation -- a previous reconstruction is
what convinced a team the endpoint was dead. Until this is done, the id alone
does not make UNGM return notices.

---

## Running

| Command | What it does |
|---|---|
| `--check-portals` | Reachability only. No parsing. |
| `--dry-run` | Scrape, filter, rank, print. Writes nothing, sends nothing, leaves the seen-database untouched. |
| `--run` | Full run. Writes `output/*.docx`, `*.xlsx`, `*.json`. Delivers nothing -- the files are the report. |
| `--capture PORTAL` | Fetches live pages to `tests/fixtures/live/`, prints per-layer row counts and quality, which layer won, and the selectors the page actually uses. `--capture all` walks every HTML portal. Under GitHub Actions the report is written to the run summary, so it can be read from a phone. |
| `--self-test` | Pipeline over fixtures with the database and output directory redirected. |
| `--portal NAME` | Limit a run to one or more portals (repeatable). An unknown key is refused rather than skipped, so a typo cannot look like a run that found nothing. |
| `--new-only` / `--no-new-only` | Report only tenders never seen before, or the whole open list. Neither flag means "whatever `state.new_only` says", which is how the scheduled run behaves. The seen-database still records everything the run collected either way. |
| `--profile COUNTRY` | Run against another country: `syria`, `iraq` or `lebanon`. Overrides `profile:` in the config file; every other setting in that file still applies. |

---

## Running another country

The matching engine takes the country as data, so a country is a file in
`profiles/`, not a code change. Three exist: `syria.yml`, `iraq.yml` and
`lebanon.yml`.

```bash
python -m syria_monitor.cli --run --profile iraq
python -m syria_monitor.cli --run --profile lebanon
```

From the Actions page, the workflow's **Which country to monitor** dropdown
does the same thing, and a test refuses a country the dropdown offers without
a profile behind it.

**Each country keeps its own seen-database.** `seen_tenders.db` stays Syria's;
Iraq gets `seen_tenders_iraq.db`, Lebanon `seen_tenders_lebanon.db`. Sharing
one would be wrong in both directions -- a new country's first run would mark
everything NEW, and a notice seen once under one country would never be
flagged NEW under another.

**Output filenames and report headings carry the country that ran**, so three
countries' runs can share an output directory and a reader can tell at a
glance which is which.

### What a new country does NOT get for free

**UNGM.** The portal needs UNGM's own numeric country id, and there is no way
to derive it -- see the note in `config.yml`. Syria's is known (2490, read
from the live dropdown). Iraq's and Lebanon's are not, so UNGM **refuses to
run** for them rather than searching with a wrong id and reporting an empty
result that looks like "no tenders in Iraq". To fix one:

```bash
python -m syria_monitor.cli --capture ungm --profile iraq
```

and put the id it prints into `portals.ungm.country_ids` in `config.yml`.
Everything else -- World Bank, TED, UK Find a Tender, UNDP, GIZ, IsDB, GTAI --
keys off the profile's ISO codes and works immediately.

**SRTF** is the Syria Recovery Trust Fund. It is Syria-only by definition and
will return nothing for the other two; that is the source, not a fault.

**Lebanon's name is ambiguous in a way Syria's is not.** "Lebanon" is a town in
at least a dozen US states, and SAM.gov and UK Find a Tender scan whole
national corpora. `lebanon.yml` suppresses those with `negative_patterns`, and
the tests pin both directions: the US towns must not match, and "Lebanon or
Jordan", "Mount Lebanon Governorate" and Arabic لبنان must still match.

---

## JavaScript-rendered portals

Plain HTTP is tried first for every page. A browser is launched only when
extraction found nothing **and** the page was diagnosed as a client-rendered
shell or a bot wall — the two failures rendering can actually fix. A genuine
layout change or a dead URL is not escalated: Chromium would not help, and
launching it would hide the real cause.

```bash
pip install -r requirements-browser.txt
playwright install chromium          # or point at an existing browser:
export PLAYWRIGHT_CHROMIUM_PATH=/path/to/chrome
```

Per portal in `config.yml`:

```yaml
undp: {enabled: true, browser: auto}     # auto (default) | always | never
```

`browser_timeout_ms`, `browser_settle_ms` and `browser_wait_for` (a CSS
selector to wait for) are also per-portal.

Without Playwright installed nothing breaks: the portal reports what it could
not do, with the install command, and the run continues with the other nine.
When a browser did produce the rows, the run diagnostics say so —
`UNDP: ok -- 12 kept of 14 fetched [rendered in a browser]` — so a portal that
quietly became JavaScript-only is visible rather than merely slower.

**This is the one scraping path that has been verified end to end here**: the
suite serves a client-rendered listing over localhost, drives real Chromium at
it, and asserts the extraction cascade then finds the rows and that the country
gate still applies.

That test skips itself when Playwright or Chromium is absent, so the main test
job needs neither. A separate CI job installs a browser and runs it with
`REQUIRE_BROWSER=1`, which turns "browser unavailable" from a skip into a
failure -- otherwise a broken install would quietly retire the only
end-to-end-verified path in the repository.

On a runner, `playwright install chromium` fetches its own browser and no path
is needed. Where a machine ships its own Chromium and the download is
unavailable, set the repository variable `PLAYWRIGHT_CHROMIUM_PATH` (Settings →
Secrets and variables → Actions → Variables); both root workflows pass it
through, and an empty value is ignored.

---

## Configuration

`config.yml` holds run settings; `profiles/syria.yml` holds country data.

| Setting | Value | Why |
|---|---|---|
| Scope | `inside_syria` only | Cross-border, regional and refugee-hosting tenders are still classified, counted and written to the excluded list every run, so what is being left out stays auditable. Widening scope is a config change. |
| Sectors | all | No sector filter; the profile's `ranking_terms` rank instead, so a blank sector field never deletes a notice. |
| Keywords | none | Consulting terms rank rather than gate. |
| Minimum value | none | No floor, and notices with no published value are kept and flagged. Most donor notices omit value entirely. |
| Notice types | all | GPNs are kept and tagged `PIPELINE — not yet biddable`. |
| Lookback | all currently open | Posted date is reported, never used to exclude. SAM.gov still gets a rolling 364-day window because its API rejects longer ranges. |
| Deadlines | expired out, missing kept | A deadline of today counts as open. |
| New-only | off | Full open list every run; unseen tenders marked `NEW`. |
| Language | Arabic kept | Original script, flagged `ar`, real RTL in Word, Arabic terms in the ranking lexicon. |
| Eligibility | flag | Restricted tenders are kept with an eligibility badge. |
| Screening | flag | Hits are annotated, never excluded. |

### Sanctions screening

Screening output is **a triage aid, never legal clearance**. No counterparty is
ever reported as clear, and every report carries each list's fetch date — a
stale list that looks current is worse than no screening at all. Residual
designations remain in force notwithstanding the 2025–26 easing, and the Caesar
repeal carries 180-day presidential certifications, so re-verify the position
rather than treating any date in this repository as settled.

### Portals

Ten are built: World Bank, EU TED, SAM.gov, UK Find a Tender, UNGM, UNDP, Syria
Recovery Trust Fund, GIZ, IsDB and GTAI (which publishes KfW's notices — KfW
does not publish tenders on its own site).

**EBRD and EIB are deliberately absent.** Syria is eligible to join the EBRD but
is not a member and is not among its countries of operations; Syria was removed
from the EIB external-mandate eligible-country list by Delegated Act in April
2012 and has not been restored. Both are core to a Jordan build and neither
belongs here. Worth revisiting rather than treating as permanent: EBRD
membership is under active advocacy, and a proposed EU–UN guarantee window
involving EIB or EBRD has first transactions expected in 2027.

**Commercial aggregators are not built.** syriatenders.com, tendersontime.com
and rebuilding-syria.com resell notices, are frequently paywalled and stale,
sometimes restrict scraping in their terms, and their provenance is
unverifiable. UN Development Business and dgMarket are legitimate donor
publication channels rather than resellers, but UNDB is subscription-based —
check access before depending on either. SRTF publishes to both, which makes
them a useful completeness cross-check on that scraper.

---

## Getting the results

Nothing is emailed. Each run writes to `output/` (gitignored):

| File | What it is |
|---|---|
| `<country>-tenders-YYYY-MM-DD.docx` | The bid-review pack: top-10 brief, live/pipeline split, per-tender detail, diagnostics. Every tender carries a clickable notice link; one without a link says why. |
| `<country>-tenders-YYYY-MM-DD.xlsx` | One row per tender, every field as a column — sort, filter, paste into a bid tracker. |
| `<country>-tenders-YYYY-MM-DD.json` | The full structured record set. This is what makes a bad run diagnosable after the fact; drop it from `output.formats` if you never debug one. |
| `<country>-tenders-YYYY-MM-DD-summary.md` | Short Markdown summary. Always written. |

Locally:

```bash
PYTHONPATH=src python -m syria_monitor.cli --run
ls output/
```

From GitHub Actions — this is the download path for scheduled runs:

1. **Actions** → **Syria tender monitor** → the run you want
2. **Artifacts** → `syria-tender-report-<run number>` (kept 90 days)

The Markdown summary is also appended to the **run summary page**, so portal
health is readable from the run itself without downloading anything. That
matters more than it sounds: health used to live in an email subject line, and
without somewhere visible to put it, a monitor that died in March gets noticed
in May.

---

## Schedule

`0 3 * * *` UTC = **06:00 Europe/Amman**, daily. GitHub Actions cron is always
UTC; Amman is UTC+3 year-round, so no DST arithmetic is needed.

Two workflows, both at the repository root, because GitHub reads workflows
from nowhere else:
- **tests** (`.github/workflows/tests.yml`), jobs `syria` and
  `syria-browser-fallback` — pyflakes plus the full offline suite on Python
  3.11 and 3.12, and the browser fallback against real Chromium. The workflow
  also carries the other two projects' jobs; they are independent of these.
- **Syria tender monitor** (`.github/workflows/syria-monitor.yml`) —
  `workflow_dispatch` (triggerable from a phone) plus the daily schedule,
  uploading the Word, Excel and JSON files as run artifacts.

Its `workflow_dispatch` inputs are **the Android app's vocabulary, not this
project's**: `scope`, `portals`, `mode`, `candidate`, with the exact option
strings the app sends. The app in `android/` dispatches whichever workflow its
Settings name and cannot be told to send anything else, so a workflow declaring
inputs of its own answers `422 Unexpected inputs provided` before a run is
created — no log, nothing to read. `tests/test_app_contract.py` holds the two
sides together. `mode` also offers "dry run" and "check reachability only" for
anyone driving it from the Actions page; "test a candidate portal (--probe)" is
Jordan-only and fails here with a message saying so rather than quietly
scraping instead.

## Knowing when it breaks

Portal health is the first line of the Markdown summary, and so the heading
of the run summary page, because a monitor that says "0 opportunities" whether
every portal failed or nothing matched goes unnoticed for weeks:

```
Syria tenders -- 6 new, 34 open | all 10 portals OK
Syria tenders -- no new opportunities, 34 open | all 10 portals OK
Syria tenders -- 2 new, 19 open | WARNING: 3 portal(s) down (UNGM, GIZ, IsDB)
ACTION NEEDED: all portals unreachable -- no data this run
```

Each run also reports the full classification split — inside-Syria,
cross-border, regional, refugee-hosting-only — because a single total says
nothing about whether the classifier is working.
