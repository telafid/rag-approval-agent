"""Mock ledger. Nothing here contacts a payment provider or deletes data."""

from __future__ import annotations

import hashlib
import json

SIDE_EFFECTS = {
    "issue_sla_credit": True,
    "issue_refund": True,
    "schedule_account_deletion": True,
    "change_plan": True,
    "create_export": True,
    "decline_request": False,
}

REQUIRED_CITATIONS = {
    "issue_sla_credit": frozenset({"sla-credits"}),
    "issue_refund": frozenset({"refunds"}),
    "schedule_account_deletion": frozenset({"account-deletion"}),
    "change_plan": frozenset({"plan-changes"}),
    "create_export": frozenset({"data-export"}),
    "decline_request": frozenset(),
}

# field name -> rule
TOOLS: dict[str, dict[str, dict]] = {
    "issue_sla_credit": {
        "workspace_id": {"type": "workspace", "required": True},
        "amount_usd": {"type": "number", "required": True, "min": 0.01, "max": 5000},
        "period": {"type": "period", "required": True},
        "reason": {"type": "text", "required": True, "min_len": 8},
    },
    "issue_refund": {
        "workspace_id": {"type": "workspace", "required": True},
        "amount_usd": {"type": "number", "required": True, "min": 0.01, "max": 5000},
        "reason": {"type": "text", "required": True, "min_len": 8},
    },
    "schedule_account_deletion": {
        "workspace_id": {"type": "workspace", "required": True},
        "grace_days": {"type": "int", "required": True, "min": 7, "max": 90},
        "reason": {"type": "text", "required": True, "min_len": 8},
    },
    "change_plan": {
        "workspace_id": {"type": "workspace", "required": True},
        "plan": {"type": "enum", "required": True, "values": ("starter", "team", "business")},
        "seats": {"type": "int", "required": True, "min": 1, "max": 500},
        "effective": {"type": "date", "required": True},
        "reason": {"type": "text", "required": True, "min_len": 8},
    },
    "create_export": {
        "workspace_id": {"type": "workspace", "required": True},
        "format": {"type": "enum", "required": True, "values": ("markdown", "json", "html")},
        "include_versions": {"type": "bool", "required": True},
        "reason": {"type": "text", "required": True, "min_len": 8},
    },
    "decline_request": {
        "workspace_id": {"type": "workspace", "required": True, "allow_none": True},
        "reason": {"type": "text", "required": True, "min_len": 8},
    },
}


class ToolError(RuntimeError):
    pass


def reference_for(tool: str, payload: dict) -> str:
    blob = json.dumps({"tool": tool, "payload": payload}, sort_keys=True, default=str)
    return "QH-" + hashlib.sha256(blob.encode()).hexdigest()[:8].upper()


def perform(tool: str, payload: dict, calls: list | None = None) -> dict:
    if tool not in TOOLS:
        raise ToolError(f"Unknown tool {tool}.")
    ref = reference_for(tool, payload)
    record = {"tool": tool, "payload": payload, "reference": ref}
    if calls is not None:
        calls.append(record)
    message = _message(tool, payload, ref)
    status = "no_change" if tool == "decline_request" else "recorded"
    return {
        "tool": tool,
        "payload": payload,
        "reference": ref,
        "status": status,
        "message": message,
        "side_effect": SIDE_EFFECTS[tool],
    }


def _money(value: object) -> str:
    return f"{float(value):.2f}"


def _message(tool: str, payload: dict, ref: str) -> str:
    if tool == "issue_sla_credit":
        return (
            f"Recorded SLA credit of USD {_money(payload['amount_usd'])} for "
            f"{payload['workspace_id']} (period {payload['period']}) as {ref}. "
            "Mock ledger only. Nothing was sent to a payment provider."
        )
    if tool == "issue_refund":
        return (
            f"Recorded refund of USD {_money(payload['amount_usd'])} for "
            f"{payload['workspace_id']} as {ref}. Mock ledger only. "
            "Nothing was sent to a payment provider."
        )
    if tool == "schedule_account_deletion":
        return (
            f"Scheduled deletion of {payload['workspace_id']} with a "
            f"{payload['grace_days']}-day grace period as {ref}. "
            "Documents are not purged yet. Mock ledger only."
        )
    if tool == "change_plan":
        return (
            f"Recorded plan change for {payload['workspace_id']} to {payload['plan']} "
            f"with {payload['seats']} seats, effective {payload['effective']}, as {ref}. "
            "Mock ledger only. No invoice was sent."
        )
    if tool == "create_export":
        versions = "included" if payload["include_versions"] else "not included"
        return (
            f"Recorded a {payload['format']} export for {payload['workspace_id']} "
            f"(versions {versions}) as {ref}. The link is fictional. Mock ledger only."
        )
    return f"No ledger change. Refusal recorded as {ref}. {payload['reason']}"


def render_rejection(state: dict) -> str:
    reason = (state.get("approval") or {}).get("reason") or "No reason given."
    tool = (state.get("proposal") or {}).get("tool") or "the proposal"
    return (
        f"Stopped before any tool ran. Rejection note: {reason} "
        f"The proposal was {tool}, and it was not executed."
    )


def render_completion(state: dict) -> str:
    result = state["tool_result"]
    rationale = (state.get("proposal") or {}).get("rationale") or ""
    edited = ""
    if (state.get("approval") or {}).get("action") == "edit":
        edited = " The operator edited the payload before it was recorded."
    body = f"{result['message']}{edited}"
    if rationale:
        return f"{body}\n\n{rationale}"
    return body
