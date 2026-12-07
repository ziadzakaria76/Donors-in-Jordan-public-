"""Shared report vocabulary."""

from __future__ import annotations

from datetime import date
from typing import Optional

from ..models import Tender
from ..screening import DISCLAIMER

SCREENING_DISCLAIMER = DISCLAIMER
# The keys are data -- they appear in config.yml, in the app's JSON contract
# and in every test -- so they keep saying "syria" whatever country runs. The
# LABELS are what a person reads, and those have to name the country that
# actually ran: a Lebanon report whose heading says "Inside Syria" is simply
# wrong, and wrong in the direction that makes a reader distrust the rest.
def link_labels(country: str = "") -> dict:
    name = country or "the target country"
    return {
        "inside_syria": f"Inside {name}",
        "cross_border_hub": "Cross-border hub",
        "regional_crisis": f"Regional {name}-crisis" if country else "Regional crisis response",
        "refugee_hosting_only": "Refugee-hosting country only",
        "unclassified": "Unclassified",
    }


# Kept for callers with no country to hand. Reads "the target country", which
# is vague but true, rather than naming the wrong one.
LINK_LABELS = link_labels()


def fmt_date(value: Optional[date]) -> str:
    return value.strftime("%d-%b-%Y") if value else "not published"


def fmt_value(tender: Tender) -> str:
    if tender.estimated_value_usd:
        return f"US$ {tender.estimated_value_usd:,.0f}"
    if tender.raw_value:
        currency = tender.raw_currency or ""
        return f"{currency} {tender.raw_value}".strip() + " (as published, not converted)"
    return "not published"


def badges(tender: Tender) -> list[str]:
    out = []
    if tender.is_new:
        out.append("NEW")
    if tender.is_pipeline:
        out.append("PIPELINE - not yet biddable")
    if tender.eligibility:
        out.append(f"ELIGIBILITY: {tender.eligibility[:80]}")
    if tender.closing_date is None:
        out.append("DEADLINE NOT PUBLISHED - verify")
    if tender.language == "ar":
        out.append("AR")
    if tender.screening:
        out.append("SANCTIONS FLAG - triage only")
    for flag in tender.value_flags:
        if flag.startswith("syp_") or flag.startswith("value_implausible"):
            out.append(flag.replace("_", " "))
    return out


def split_live_pipeline(tenders: list[Tender]) -> tuple[list[Tender], list[Tender]]:
    live = [t for t in tenders if not t.is_pipeline]
    pipeline = [t for t in tenders if t.is_pipeline]
    return live, pipeline
