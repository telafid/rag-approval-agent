"""Recorded demo traces.

Playback runs these texts through the real graph and the real approval
interrupt. No tokens are purchased by replaying them. The hybrid trace shows
what a billed cloud reasoning node would have cost at the configured notional
rate.
"""

from __future__ import annotations

import json

from app.facts import ACCOUNTS, DELETION_GRACE_DAYS, INCIDENT, SCENARIO_DATE, deletion_purge_date
from app.policy import availability_label, claim_age_days, sla_credit_usd

DEFAULT_DELAYS_MS = {
    "classify": 420,
    "retrieve": 280,
    "grade": 560,
    "reason": 900,
    "propose": 640,
    "execute": 380,
    "respond": 420,
}


def _grades(kept: dict[str, str], dropped: dict[str, str]) -> str:
    items = [{"id": key, "relevant": True, "reason": text} for key, text in kept.items()]
    items += [{"id": key, "relevant": False, "reason": text} for key, text in dropped.items()]
    return json.dumps({"grades": items})


def _proposal(tool: str, payload: dict, citations: list[str], rationale: str) -> str:
    return json.dumps(
        {
            "tool": tool,
            "payload": payload,
            "citations": citations,
            "rationale": rationale,
        }
    )


def _build() -> dict[str, dict]:
    amount = sla_credit_usd("ACME-123")
    avail = availability_label()
    age = claim_age_days()
    purge = deletion_purge_date().isoformat()
    sla_rationale = (
        f"ACME-123 ({ACCOUNTS['ACME-123']['name']}) is a Business workspace on cell "
        f"{INCIDENT['cell']} with a monthly fee of USD {ACCOUNTS['ACME-123']['monthly_fee_usd']}. "
        f"Incident {INCIDENT['id']} records {INCIDENT['minutes']} minutes of downtime on "
        f"12 March 2026, and the uptime note computes availability at {avail} percent. "
        "The SLA policy pays 10 percent of the monthly fee when Business availability is "
        f"below 99.9 percent and at or above 99.5 percent. Ten percent of 400 is {amount}. "
        f"The scenario date {SCENARIO_DATE.isoformat()} is {age} days after 31 March 2026, "
        "inside the 60 day claim window. I propose an SLA credit of USD "
        f"{amount} for period {INCIDENT['period']}. The mock ledger does not update until this is approved."
    )
    deletion_rationale = (
        f"HARBOR-88 ({ACCOUNTS['HARBOR-88']['name']}) has an owner deletion request dated "
        f"{SCENARIO_DATE.isoformat()}. The deletion policy makes the workspace read-only now "
        f"and purges it after {DELETION_GRACE_DAYS} days, on {purge}. Export links last 7 days. "
        "Billing stops at the end of grace, not today. I propose scheduling that purge. "
        "Nothing is deleted before approval."
    )
    refund_rationale = (
        f"PINE-14 ({ACCOUNTS['PINE-14']['name']}) is on an annual Team plan charged on "
        "11 March 2026 for USD 1200. On 20 April 2026 the charge is 40 days old. "
        "The refund policy allows a full annual refund only within 14 days, with no proration "
        "after that. The term runs through 11 March 2027. I propose declining the refund. "
        "Approving this records the refusal and does not move money."
    )
    upgrade_rationale = (
        f"NORTH-7 ({ACCOUNTS['NORTH-7']['name']}) is on Starter at USD 20 per month with "
        "4 seats. The request is Business with 6 seats on 20 April 2026. Business requires "
        "at least 5 seats and includes up to 25 seats in the USD 400 fee. Six seats qualifies, "
        "and upgrades take effect the same day. I propose recording the plan change. "
        "Proration is left to billing. This tool only records the approved change."
    )
    export_rationale = (
        f"CEDAR-2 ({ACCOUNTS['CEDAR-2']['name']}) is a Business workspace, so Markdown, JSON, "
        "and HTML exports are all allowed. The request is Markdown of current pages, so "
        "include_versions is false. Export links live for 24 hours and do not delete the "
        "workspace or change the plan. I propose recording that export."
    )
    return {
        "sla-credit": {
            "id": "sla-credit",
            "title": "SLA credit",
            "blurb": "Issue a Business-plan credit for the March incident.",
            "request": (
                "ACME-123 had 144 minutes of downtime in March 2026. "
                "What SLA credit should we issue?"
            ),
            "hybrid": False,
            "models": {
                "classify": ("qwen3:4b", "local"),
                "grade": ("granite3.2:2b", "local"),
                "reason": ("llama3.2:3b", "local"),
                "propose": ("gemma3:4b", "local"),
            },
            "tokens": {
                "classify": (340, 48),
                "grade": (980, 110),
                "reason": (1240, 260),
                "propose": (890, 150),
            },
            "embed": {
                "model": "nomic-embed-text",
                "provider": "local",
                "input_tokens": 510,
            },
            "delays_ms": {
                "classify": 640,
                "retrieve": 380,
                "grade": 820,
                "reason": 1500,
                "propose": 980,
                "execute": 520,
                "respond": 640,
            },
            "retrieval": [
                {"id": "sla-credits", "score": 0.86},
                {"id": "uptime-2026-03", "score": 0.81},
                {"id": "workspace-directory", "score": 0.74},
                {"id": "refunds", "score": 0.34},
                {"id": "security-incidents", "score": 0.29},
            ],
            "llm": {
                "classify": json.dumps(
                    {
                        "intent": "sla_credit",
                        "workspace_id": "ACME-123",
                        "summary": "Operator wants the March 2026 SLA credit for ACME-123.",
                    }
                ),
                "grade": _grades(
                    {
                        "sla-credits": "Defines the Business credit bands.",
                        "uptime-2026-03": "Records the March incident and 99.677 percent availability.",
                        "workspace-directory": "ACME-123 is Business on eu-central-1 at USD 400.",
                    },
                    {
                        "refunds": "Refunds are a different ledger action.",
                        "security-incidents": "A security notice is not a credit.",
                    },
                ),
                "reason": sla_rationale,
                "propose": _proposal(
                    "issue_sla_credit",
                    {
                        "workspace_id": "ACME-123",
                        "amount_usd": amount,
                        "period": INCIDENT["period"],
                        "reason": (
                            f"{INCIDENT['id']}: availability {avail} percent is in the "
                            "10 percent Business band on a USD 400 fee."
                        ),
                    },
                    ["sla-credits", "uptime-2026-03", "workspace-directory"],
                    sla_rationale,
                ),
            },
        },
        "account-deletion": {
            "id": "account-deletion",
            "title": "Account deletion",
            "blurb": "Schedule the 30 day grace period. Do not purge yet.",
            "request": (
                "The owner of HARBOR-88 asked to delete the workspace and all documents. "
                "What should we schedule?"
            ),
            "hybrid": False,
            "models": {
                "classify": ("llama3.2:3b", "local"),
                "grade": ("llama3.2:3b", "local"),
                "reason": ("llama3.2:3b", "local"),
                "propose": ("llama3.2:3b", "local"),
            },
            "tokens": {
                "classify": (300, 42),
                "grade": (860, 96),
                "reason": (1020, 210),
                "propose": (770, 130),
            },
            "embed": {"model": "nomic-embed-text", "provider": "local", "input_tokens": 470},
            "delays_ms": {
                "classify": 580,
                "retrieve": 340,
                "grade": 760,
                "reason": 1280,
                "propose": 860,
                "execute": 480,
                "respond": 560,
            },
            "retrieval": [
                {"id": "account-deletion", "score": 0.9},
                {"id": "workspace-directory", "score": 0.72},
                {"id": "retention", "score": 0.55},
                {"id": "data-export", "score": 0.33},
                {"id": "acceptable-use", "score": 0.24},
            ],
            "llm": {
                "classify": json.dumps(
                    {
                        "intent": "account_deletion",
                        "workspace_id": "HARBOR-88",
                        "summary": "Owner wants HARBOR-88 deleted.",
                    }
                ),
                "grade": _grades(
                    {
                        "account-deletion": "Sets the 30 day grace period.",
                        "workspace-directory": "Confirms the owner request on the scenario date.",
                        "retention": "Says purge follows the deletion grace period.",
                    },
                    {
                        "data-export": "Export links are a side note, not the action.",
                        "acceptable-use": "No suspension or court order is involved.",
                    },
                ),
                "reason": deletion_rationale,
                "propose": _proposal(
                    "schedule_account_deletion",
                    {
                        "workspace_id": "HARBOR-88",
                        "grace_days": DELETION_GRACE_DAYS,
                        "reason": f"Owner request on {SCENARIO_DATE.isoformat()}. Purge on {purge}.",
                    },
                    ["account-deletion", "workspace-directory", "retention"],
                    deletion_rationale,
                ),
            },
        },
        "refund-window": {
            "id": "refund-window",
            "title": "Refund refusal",
            "blurb": "The annual charge is outside the 14 day window.",
            "request": (
                "Can we refund the annual Team plan for PINE-14? The charge was 40 days ago."
            ),
            "hybrid": False,
            "models": {
                "classify": ("gemma3:4b", "local"),
                "grade": ("gemma3:4b", "local"),
                "reason": ("gemma3:4b", "local"),
                "propose": ("gemma3:4b", "local"),
            },
            "tokens": {
                "classify": (310, 40),
                "grade": (840, 90),
                "reason": (990, 200),
                "propose": (760, 120),
            },
            "embed": {"model": "nomic-embed-text", "provider": "local", "input_tokens": 440},
            "delays_ms": {
                "classify": 600,
                "retrieve": 320,
                "grade": 740,
                "reason": 1200,
                "propose": 820,
                "execute": 460,
                "respond": 540,
            },
            "retrieval": [
                {"id": "refunds", "score": 0.92},
                {"id": "workspace-directory", "score": 0.7},
                {"id": "sla-credits", "score": 0.31},
                {"id": "seat-billing", "score": 0.22},
            ],
            "llm": {
                "classify": json.dumps(
                    {
                        "intent": "refund",
                        "workspace_id": "PINE-14",
                        "summary": "Operator asks to refund the annual PINE-14 charge.",
                    }
                ),
                "grade": _grades(
                    {
                        "refunds": "States the 14 day annual window and the 40 day age.",
                        "workspace-directory": "Confirms the charge date and the USD 1200 fee.",
                    },
                    {
                        "sla-credits": "No downtime credit was requested.",
                        "seat-billing": "Seat changes are not a refund.",
                    },
                ),
                "reason": refund_rationale,
                "propose": _proposal(
                    "decline_request",
                    {
                        "workspace_id": "PINE-14",
                        "reason": (
                            "Annual charge on 11 March 2026 is 40 days old on 20 April 2026. "
                            "The refund window is 14 days and there is no proration."
                        ),
                    },
                    ["refunds", "workspace-directory"],
                    refund_rationale,
                ),
            },
        },
        "plan-upgrade": {
            "id": "plan-upgrade",
            "title": "Plan upgrade",
            "blurb": "Move NORTH-7 from Starter to Business with 6 seats.",
            "request": "Upgrade NORTH-7 from Starter to Business with 6 seats, effective today.",
            "hybrid": False,
            "models": {
                "classify": ("phi4-mini", "local"),
                "grade": ("phi4-mini", "local"),
                "reason": ("phi4-mini", "local"),
                "propose": ("phi4-mini", "local"),
            },
            "tokens": {
                "classify": (280, 36),
                "grade": (800, 88),
                "reason": (960, 190),
                "propose": (740, 128),
            },
            "embed": {"model": "nomic-embed-text", "provider": "local", "input_tokens": 430},
            "delays_ms": {
                "classify": 560,
                "retrieve": 300,
                "grade": 700,
                "reason": 1180,
                "propose": 800,
                "execute": 440,
                "respond": 520,
            },
            "retrieval": [
                {"id": "plan-changes", "score": 0.9},
                {"id": "workspace-directory", "score": 0.71},
                {"id": "seat-billing", "score": 0.66},
                {"id": "api-limits", "score": 0.28},
            ],
            "llm": {
                "classify": json.dumps(
                    {
                        "intent": "plan_change",
                        "workspace_id": "NORTH-7",
                        "summary": "Upgrade NORTH-7 to Business with 6 seats.",
                    }
                ),
                "grade": _grades(
                    {
                        "plan-changes": "Business minimum is 5 seats and upgrades are same-day.",
                        "workspace-directory": "NORTH-7 is Starter and asked for 6 seats.",
                        "seat-billing": "Business includes 25 seats in the USD 400 fee.",
                    },
                    {"api-limits": "Rate limits are not the request."},
                ),
                "reason": upgrade_rationale,
                "propose": _proposal(
                    "change_plan",
                    {
                        "workspace_id": "NORTH-7",
                        "plan": "business",
                        "seats": 6,
                        "effective": SCENARIO_DATE.isoformat(),
                        "reason": "Move NORTH-7 from starter to business with 6 seats.",
                    },
                    ["plan-changes", "workspace-directory", "seat-billing"],
                    upgrade_rationale,
                ),
            },
        },
        "hybrid-export": {
            "id": "hybrid-export",
            "title": "Hybrid export",
            "blurb": "Scripted hybrid. Reasoning is labeled gpt-oss:20b. Cloud is not called.",
            "request": "Export current pages for CEDAR-2 as Markdown, without older versions.",
            "hybrid": True,
            "models": {
                "classify": ("qwen3:4b", "local"),
                "grade": ("qwen3:4b", "local"),
                "reason": ("gpt-oss:20b", "cloud"),
                "propose": ("qwen3:4b", "local"),
            },
            "tokens": {
                "classify": (290, 38),
                "grade": (870, 92),
                "reason": (1800, 320),
                "propose": (810, 140),
            },
            "embed": {"model": "nomic-embed-text", "provider": "local", "input_tokens": 460},
            "delays_ms": {
                "classify": 600,
                "retrieve": 360,
                "grade": 780,
                "reason": 1800,
                "propose": 860,
                "execute": 500,
                "respond": 580,
            },
            "retrieval": [
                {"id": "data-export", "score": 0.93},
                {"id": "workspace-directory", "score": 0.68},
                {"id": "retention", "score": 0.42},
                {"id": "subprocessors", "score": 0.19},
            ],
            "llm": {
                "classify": json.dumps(
                    {
                        "intent": "data_export",
                        "workspace_id": "CEDAR-2",
                        "summary": "Export CEDAR-2 current pages as Markdown.",
                    }
                ),
                "grade": _grades(
                    {
                        "data-export": "Business may export Markdown, and versions are opt-in.",
                        "workspace-directory": "CEDAR-2 is Business and asked for Markdown.",
                        "retention": "Versions exist, but the request excludes them.",
                    },
                    {"subprocessors": "The subprocessor list is not an export of the workspace."},
                ),
                "reason": export_rationale,
                "propose": _proposal(
                    "create_export",
                    {
                        "workspace_id": "CEDAR-2",
                        "format": "markdown",
                        "include_versions": False,
                        "reason": "Owner export of current pages for CEDAR-2.",
                    },
                    ["data-export", "workspace-directory", "retention"],
                    export_rationale,
                ),
            },
        },
    }


def scripted_catalog() -> dict[str, dict]:
    """Hand-written traces. Recording never rewrites the hybrid one."""
    from app.trace_store import annotate_scripted

    return annotate_scripted(_build())


def load_traces() -> dict[str, dict]:
    from app.trace_store import RECORDED_PATH, merge_recorded, read_recorded

    catalog = scripted_catalog()
    payload = read_recorded(RECORDED_PATH)
    if payload is None:
        return catalog
    return merge_recorded(catalog, payload)


TRACES = load_traces()


def list_examples() -> list[dict]:
    examples = []
    for trace in TRACES.values():
        provenance = trace.get("provenance") or {}
        examples.append(
            {
                "id": trace["id"],
                "title": trace["title"],
                "blurb": trace["blurb"],
                "request": trace["request"],
                "hybrid": trace["hybrid"],
                "origin": trace.get("origin", "scripted"),
                "provenance_label": provenance.get("label", "scripted"),
                "models": {
                    node: {"model": model, "provider": provider}
                    for node, (model, provider) in trace["models"].items()
                },
            }
        )
    return examples
