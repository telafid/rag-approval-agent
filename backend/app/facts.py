"""Structured facts for the fictional Quillharbor corpus.

The markdown policies are the text the retriever sees. These values are the
same numbers, kept here so the demo policy checks and the tests cannot drift
from the story.
"""

from datetime import date, timedelta

SCENARIO_DATE = date(2026, 4, 20)

INCIDENT = {
    "id": "QH-INC-2026-0312",
    "day": date(2026, 3, 12),
    "window": "14:10–16:34 UTC",
    "minutes": 144,
    "days_in_month": 31,
    "period": "2026-03",
    "cell": "eu-central-1",
    "claim_days": 60,
    "workspaces": ("ACME-123",),
}

ACCOUNTS: dict[str, dict] = {
    "ACME-123": {
        "name": "Aster Notebooks",
        "plan": "business",
        "monthly_fee_usd": 400,
        "cell": "eu-central-1",
        "seats": 18,
        "billing": "monthly",
        "email": "billing@aster-notebooks.example",
    },
    "HARBOR-88": {
        "name": "Harbor Tea Notes",
        "plan": "team",
        "monthly_fee_usd": 120,
        "cell": "us-east-1",
        "seats": 8,
        "billing": "monthly",
        "email": "owner@harbor-tea-notes.example",
    },
    "PINE-14": {
        "name": "Pine and Paper",
        "plan": "team",
        "monthly_fee_usd": 0,
        "annual_fee_usd": 1200,
        "cell": "us-west-2",
        "seats": 8,
        "billing": "annual",
        "charged_on": date(2026, 3, 11),
        "term_end": date(2027, 3, 11),
        "email": "billing@pine-and-paper.example",
    },
    "NORTH-7": {
        "name": "Northglass Labs",
        "plan": "starter",
        "monthly_fee_usd": 20,
        "cell": "us-east-1",
        "seats": 4,
        "billing": "monthly",
        "email": "ops@northglass-labs.example",
    },
    "CEDAR-2": {
        "name": "Cedar Field Notes",
        "plan": "business",
        "monthly_fee_usd": 400,
        "cell": "eu-central-1",
        "seats": 11,
        "billing": "monthly",
        "email": "owner@cedar-field-notes.example",
    },
}

DELETION_GRACE_DAYS = 30
REFUND_WINDOW_DAYS = 14
BUSINESS_MIN_SEATS = 5
BUSINESS_INCLUDED_SEATS = 25
BUSINESS_MONTHLY_FEE = 400
EXPORT_LINK_HOURS = 24


def deletion_purge_date() -> date:
    return SCENARIO_DATE + timedelta(days=DELETION_GRACE_DAYS)
