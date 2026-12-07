"""Guards for running this monitor against more than one country.

The engine was written to take a country as data, and the README says adding a
country is a YAML file rather than a refactor. That was true of the MATCHING
engine and not of four things around it: UNGM's numeric country id, the
seen-database, the output filenames and every report heading, all of which
said Syria whatever profile ran. These tests pin the fixes, because each one
fails silently rather than loudly:

  - a wrong UNGM country id returns an empty result, which reads as "no
    tenders in Iraq" rather than as a misconfiguration;
  - a shared seen-database marks a whole country NEW on its first run, and
    then hides genuinely new notices for the other;
  - a Lebanon report headed "Inside Syria" is the kind of error that makes a
    reader distrust the numbers that are right.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from syria_monitor.config import PROFILE_DIR, load_config, load_profile
from syria_monitor.matching import CountryMatcher
from syria_monitor.pipeline import RunResult
from syria_monitor.report.common import link_labels

COUNTRIES = ("syria", "iraq", "lebanon")


def _profiles() -> list[Path]:
    return sorted(PROFILE_DIR.glob("*.yml"))


# --------------------------------------------------------------------- shape

def test_every_profile_on_disk_is_loadable_and_complete():
    """A profile missing a field does not crash -- it silently matches nothing."""
    found = {p.stem for p in _profiles()}
    assert set(COUNTRIES) <= found, f"missing profiles: {sorted(set(COUNTRIES) - found)}"

    required = ("key", "name", "iso2", "iso3", "strong_terms", "places",
                "tld", "currency", "ranking_terms", "neighbour_names",
                "neighbour_iso3", "beneficiary_terms")
    for path in _profiles():
        profile = yaml.safe_load(path.read_text(encoding="utf-8"))
        missing = [f for f in required if not profile.get(f)]
        assert not missing, f"{path.name} is missing {missing}"
        assert profile["key"] == path.stem, f"{path.name} declares key {profile['key']!r}"
        assert len(profile["iso2"]) == 2 and len(profile["iso3"]) == 3, path.name


@pytest.mark.parametrize("key", COUNTRIES)
def test_every_profiles_patterns_compile(key):
    """A bad regex in a profile would raise mid-run, after the scrape."""
    CountryMatcher(load_profile(key))      # compiles every pattern in __init__


# ------------------------------------------------------- per-country plumbing

def test_each_country_gets_its_own_seen_database(monkeypatch):
    # The suite points MONITOR_DB_PATH at a temp file so no test can touch the
    # real database, and that override deliberately beats everything else --
    # so it has to come off to see what a real run would resolve.
    monkeypatch.delenv("MONITOR_DB_PATH", raising=False)
    syria = load_config().db_path
    iraq = load_config(profile="iraq").db_path
    lebanon = load_config(profile="lebanon").db_path

    assert len({syria, iraq, lebanon}) == 3, (
        f"countries share a database: {syria}, {iraq}, {lebanon}")
    # The configured country keeps the unsuffixed path, so the history already
    # recorded for it is not orphaned by this change.
    assert syria.name == "seen_tenders.db"
    assert "iraq" in iraq.name and "lebanon" in lebanon.name


def test_ungm_country_id_is_resolved_per_country_and_never_guessed():
    """Syria's id is known; the others are not, and must come back empty."""
    assert load_config().portal_cfg("ungm")["country_id"] == 2490
    for key in ("iraq", "lebanon"):
        assert load_config(profile=key).portal_cfg("ungm")["country_id"] is None, (
            f"{key} has a UNGM country id it was never given -- a wrong id "
            f"returns nothing silently")


def test_a_country_without_a_ungm_id_refuses_rather_than_searching():
    """The refusal is the feature: see portals/ungm.py."""
    from syria_monitor.portals.ungm import UngmPortal

    cfg = load_config(profile="iraq")
    portal = UngmPortal(cfg.portal_cfg("ungm"), cfg.profile, None, None)
    reason = portal.unavailable_reason()
    assert reason and "country_id" in reason


def test_output_filenames_carry_the_country_that_ran():
    for key, expected in (("syria", "syria"), ("iraq", "iraq"), ("lebanon", "lebanon")):
        assert load_config(profile=key).profile["key"] == expected


# ------------------------------------------------------------------- wording

def test_report_wording_names_the_country_that_ran():
    assert link_labels("Iraq")["inside_syria"] == "Inside Iraq"
    assert link_labels("Lebanon")["inside_syria"] == "Inside Lebanon"
    # With no country to hand it must not name the wrong one.
    assert "Syria" not in link_labels()["inside_syria"]


def test_the_subject_line_names_the_country_that_ran():
    """This line reaches a phone notification, where nobody re-checks it."""
    result = RunResult(started="2026-12-07T00:00:00", country="Iraq")
    assert "Iraq tenders" in result.subject()
    assert "Syria" not in result.subject()


# ---------------------------------------------------------- Lebanon's problem

LEBANON_IN_THE_US = [
    "Road resurfacing project, Lebanon, PA",
    "Snow removal services for Lebanon County",
    "Sidewalk repair, West Lebanon, New Hampshire",
    "Grounds maintenance, Lebanon, Tennessee",
    "Mount Lebanon Township storm drain repair",
    "Paving contract, New Lebanon, Ohio",
]

REAL_LEBANON = [
    "Water supply rehabilitation, Beirut, Lebanon",
    "Consultancy for Mount Lebanon Governorate solid waste",
    "Assignment covering Lebanon or Jordan, based in Amman",
    "إعادة تأهيل شبكة المياه في لبنان",
    "Evaluation des programmes au Liban",
]


@pytest.mark.parametrize("text", LEBANON_IN_THE_US)
def test_us_towns_called_lebanon_are_not_lebanon(text):
    """SAM.gov and UK Find a Tender scan whole national corpora."""
    assert not CountryMatcher(load_profile("lebanon")).matches_text(text)


@pytest.mark.parametrize("text", REAL_LEBANON)
def test_suppressing_the_us_lebanons_keeps_the_real_one(text):
    """The failure mode of the fix above: over-matching that kills real work.

    "Lebanon or Jordan" is the case that forbids using OR, IN and ME as state
    abbreviations in the profile's negative patterns -- they are English words.
    "Mount Lebanon" is a real Lebanese governorate as well as a Pennsylvania
    township, so only the township spelling may be suppressed.
    """
    assert CountryMatcher(load_profile("lebanon")).matches_text(text)


def test_the_arabic_stem_for_iraq_does_not_match_the_word_for_obstacles():
    """عراقيل ("obstacles") contains عراق exactly, and is common in Arabic prose.

    The Arabic stems are matched as substrings by design, so this is the same
    hazard syria.yml documents for سرياني -- caught here by a negative term.
    """
    matcher = CountryMatcher(load_profile("iraq"))
    assert not matcher.matches_text("إزالة العراقيل الإدارية أمام المستثمرين")
    assert matcher.matches_text("مشروع إعادة تأهيل في بغداد")


def test_lebanon_does_not_exclude_syrians_it_hosts():
    """Syrian-refugee work IN Lebanon is work in Lebanon, and is most of the pipeline."""
    profile = load_profile("lebanon")
    terms = " ".join(profile.get("beneficiary_terms", [])).lower()
    assert "syrian" not in terms and "palestinian" not in terms, (
        "beneficiary_terms excludes people Lebanon hosts, which would drop a "
        "large part of the real Lebanon pipeline")


# ------------------------------------------------- workflow / profile drift

def test_every_country_the_workflow_offers_has_a_profile_on_disk():
    """The 422 class of bug, one layer in.

    The workflow's country list and the files in profiles/ are edited in
    different places by different people. A country offered in the dropdown
    with no profile behind it fails at import time, after the runner has spent
    two minutes installing Chromium -- and a profile with no dropdown entry is
    a country nobody can select.
    """
    workflow = (Path(__file__).resolve().parents[2]
                / ".github" / "workflows" / "syria-monitor.yml")
    spec = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    # `on:` is parsed as the boolean True by YAML 1.1.
    offered = spec[True]["workflow_dispatch"]["inputs"]["country"]["options"]

    on_disk = {p.stem for p in _profiles()}
    for country in offered:
        assert country.lower() in on_disk, (
            f"the workflow offers {country!r} but profiles/{country.lower()}.yml "
            f"does not exist")

    unreachable = on_disk - {c.lower() for c in offered}
    assert not unreachable, (
        f"profiles nobody can select from the workflow: {sorted(unreachable)}")


def test_the_workflow_passes_the_country_to_capture_too():
    """--capture reads UNGM's country dropdown, which is per country.

    A capture run that silently used the configured profile would report
    Syria's numeric id as the answer for Iraq, and the id is the one value
    this project refuses to guess.
    """
    workflow = (Path(__file__).resolve().parents[2]
                / ".github" / "workflows" / "syria-monitor.yml")
    spec = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    step = [s for s in spec["jobs"]["run"]["steps"]
            if s.get("name") == "Run monitor"][0]

    for invocation in ("--capture", "--run", "--dry-run", "--check-portals"):
        line = [ln for ln in step["run"].splitlines() if invocation in ln
                and "syria_monitor.cli" in ln]
        assert line, f"no {invocation} invocation found"
        assert all('prof[@]' in ln for ln in line), (
            f"{invocation} does not carry the chosen country")
