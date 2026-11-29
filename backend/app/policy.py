"""Deterministic readings of the Quillharbor facts.

The live model is asked to do this from retrieved text. Demo mode and tests
use these functions so a run still reaches the approval checkpoint with no
model process. The functions do not talk to a ledger.
"""

from __future__ import annotations

import re

from app.facts import (
    ACCOUNTS,
    BUSINESS_MIN_SEATS,
    DELETION_GRACE_DAYS,
    INCIDENT,
    REFUND_WINDOW_DAYS,
    SCENARIO_DATE,
    deletion_purge_date,
)

INTENTS = (
    "sla_credit",
    "account_deletion",
    "refund",
    "plan_change",
    "data_export",
    "other",
)

_WORKSPACE = re.compile(r"\b([A-Z][A-Z0-9]*-\d+)\b")


def availability_ratio() -> float:
    total = INCIDENT["days_in_month"] * 24 * 60
    return 1 - INCIDENT["minutes"] / total


def availability_label() -> str:
    return f"{availability_ratio() * 100:.3f}"


def credit_fraction(ratio: float) -> float:
    if ratio >= 0.999:
        return 0.0
    if ratio >= 0.995:
        return 0.10
    if ratio >= 0.990:
        return 0.25
    return 0.50


def sla_credit_usd(workspace_id: str | None) -> int | None:
    """Return the dollar credit, 0 when the band pays nothing, or None if no claim exists."""
    account = ACCOUNTS.get(workspace_id or "")
    if account is None:
        return None
    if account["plan"] != "business":
        return None
    if account["cell"] != INCIDENT["cell"]:
        return None
    if workspace_id not in INCIDENT["workspaces"]:
        return None
    fraction = credit_fraction(availability_ratio())
    if fraction <= 0:
        return 0
    return int(round(account["monthly_fee_usd"] * fraction))


def claim_age_days() -> int:
    month_end_days = (SCENARIO_DATE - INCIDENT["day"].replace(day=INCIDENT["days_in_month"])).days
    return month_end_days


def classify_request(text: str) -> tuple[str, str | None]:
    match = _WORKSPACE.search(text)
    workspace_id = match.group(1) if match else None
    lowered = text.lower()
    if any(word in lowered for word in ("sla", "credit", "downtime", "availability")):
        return "sla_credit", workspace_id
    if any(word in lowered for word in ("delet", "purge", "erase")):
        return "account_deletion", workspace_id
    if any(word in lowered for word in ("refund", "money back", "chargeback")):
        return "refund", workspace_id
    if any(word in lowered for word in ("upgrade", "downgrade", "plan", "seat")):
        return "plan_change", workspace_id
    if any(word in lowered for word in ("export", "download", "markdown", "dump")):
        return "data_export", workspace_id
    return "other", workspace_id


def refund_block_reason(workspace_id: str | None) -> str | None:
    """None when a refund is allowed. A string when it must be declined."""
    account = ACCOUNTS.get(workspace_id or "")
    if account is None:
        return "That workspace is not in the directory."
    if account["billing"] != "annual":
        return "Only the annual-plan example is encoded for this demo corpus."
    charged = account["charged_on"]
    age = (SCENARIO_DATE - charged).days
    if age <= REFUND_WINDOW_DAYS:
        return None
    term = account["term_end"].isoformat()
    return (
        f"{workspace_id} ({account['name']}) was charged on {charged.isoformat()} "
        f"for an annual plan. On {SCENARIO_DATE.isoformat()} that charge is {age} days old. "
        f"The refund window is {REFUND_WINDOW_DAYS} days, and there is no proration after that. "
        f"The term runs through {term}."
    )


def deletion_payload(workspace_id: str | None) -> dict | None:
    account = ACCOUNTS.get(workspace_id or "")
    if account is None:
        return None
    purge = deletion_purge_date().isoformat()
    return {
        "workspace_id": workspace_id,
        "grace_days": DELETION_GRACE_DAYS,
        "reason": (
            f"Owner request on {SCENARIO_DATE.isoformat()}. "
            f"Read-only now, purge on {purge}."
        ),
    }


def plan_payload(
    workspace_id: str | None,
    plan: str = "business",
    seats: int = 6,
) -> tuple[dict | None, str | None]:
    account = ACCOUNTS.get(workspace_id or "")
    if account is None:
        return None, "That workspace is not in the directory."
    if plan == "business" and seats < BUSINESS_MIN_SEATS:
        return None, f"Business requires at least {BUSINESS_MIN_SEATS} seats."
    return (
        {
            "workspace_id": workspace_id,
            "plan": plan,
            "seats": seats,
            "effective": SCENARIO_DATE.isoformat(),
            "reason": (
                f"Move {workspace_id} from {account['plan']} to {plan} "
                f"with {seats} seats."
            ),
        },
        None,
    )


def export_payload(
    workspace_id: str | None,
    fmt: str = "markdown",
    include_versions: bool = False,
) -> tuple[dict | None, str | None]:
    account = ACCOUNTS.get(workspace_id or "")
    if account is None:
        return None, "That workspace is not in the directory."
    if account["plan"] == "starter" and fmt != "markdown":
        return None, "Starter workspaces can export Markdown only."
    return (
        {
            "workspace_id": workspace_id,
            "format": fmt,
            "include_versions": include_versions,
            "reason": f"Owner export of current pages for {workspace_id}.",
        },
        None,
    )
