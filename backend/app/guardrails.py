"""Stop a side-effecting tool unless the proposal is cited and well-formed.

Approval is a separate gate in the graph. These checks run before that pause,
so a bad model reply becomes a decline instead of a ledger write.
"""

from __future__ import annotations

import re

from app.tools import REQUIRED_CITATIONS, SIDE_EFFECTS, TOOLS

_WORKSPACE = re.compile(r"[A-Z][A-Z0-9]*-\d+")
_PERIOD = re.compile(r"\d{4}-\d{2}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class PayloadError(ValueError):
    pass


def validate_payload(tool: str, payload: object, *, reject_unknown: bool) -> dict:
    if tool not in TOOLS:
        raise PayloadError(f"Unknown tool {tool}.")
    if not isinstance(payload, dict):
        raise PayloadError("Payload must be an object.")
    spec = TOOLS[tool]
    unknown = sorted(set(payload) - set(spec))
    if reject_unknown and unknown:
        raise PayloadError("Unknown fields: " + ", ".join(unknown) + ".")
    normalized: dict = {}
    for name, rule in spec.items():
        if name not in payload or payload[name] is None:
            if rule["required"]:
                raise PayloadError(f"Missing {name}.")
            continue
        normalized[name] = _coerce(name, payload[name], rule)
    return normalized


def apply_guardrails(raw: object, chunks: list[dict]) -> dict:
    used = [chunk["id"] for chunk in chunks if chunk.get("used")]
    if not isinstance(raw, dict):
        return _decline(None, "The model did not return a proposal object.", used)
    tool = raw.get("tool")
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}
    workspace = payload.get("workspace_id") if isinstance(payload, dict) else None
    cited = [item for item in raw.get("citations") or [] if isinstance(item, str)]
    citations = [item for item in cited if item in used]
    rationale = str(raw.get("rationale") or "").strip()
    if tool not in TOOLS:
        return _decline(workspace, "The model named a tool that is not allowed.", used)
    try:
        normalized = validate_payload(tool, payload, reject_unknown=False)
    except PayloadError as exc:
        return _decline(workspace, f"The proposal payload was rejected: {exc}", used)
    required = REQUIRED_CITATIONS[tool]
    if SIDE_EFFECTS[tool] and not required.issubset(citations):
        return _decline(
            workspace,
            "The proposal did not cite the policy that authorizes this action.",
            used,
        )
    grounded = (not required or required.issubset(citations)) and (
        bool(citations) or not SIDE_EFFECTS[tool]
    )
    return {
        "tool": tool,
        "payload": normalized,
        "citations": citations,
        "rationale": rationale or "Proposed from the retrieved policies.",
        "grounded": grounded,
        "requires_approval": True,
        "side_effect": SIDE_EFFECTS[tool],
        "rewritten": False,
    }


def _decline(workspace: object, reason: str, citations: list[str]) -> dict:
    text = reason.strip()
    if len(text) < 8:
        text = f"{text} Refusal.".strip()
    workspace_id = workspace if isinstance(workspace, str) and workspace else "NONE"
    cites = [item for item in citations if isinstance(item, str)][:4]
    return {
        "tool": "decline_request",
        "payload": {"workspace_id": workspace_id, "reason": text[:500]},
        "citations": cites,
        "rationale": text[:500],
        "grounded": bool(cites),
        "requires_approval": True,
        "side_effect": False,
        "rewritten": True,
    }


def _coerce(name: str, value: object, rule: dict) -> object:
    kind = rule["type"]
    if kind == "text":
        if not isinstance(value, str):
            raise PayloadError(f"{name} must be a string.")
        text = value.strip()
        if len(text) < rule.get("min_len", 1):
            raise PayloadError(f"{name} is too short.")
        return text[:500]
    if kind == "workspace":
        if value == "NONE" and rule.get("allow_none"):
            return "NONE"
        if not isinstance(value, str) or not _WORKSPACE.fullmatch(value):
            raise PayloadError(f"{name} must look like ACME-123.")
        return value
    if kind == "period":
        if not isinstance(value, str) or not _PERIOD.fullmatch(value):
            raise PayloadError(f"{name} must be YYYY-MM.")
        return value
    if kind == "date":
        if not isinstance(value, str) or not _DATE.fullmatch(value):
            raise PayloadError(f"{name} must be YYYY-MM-DD.")
        return value
    if kind == "enum":
        if not isinstance(value, str) or value not in rule["values"]:
            allowed = ", ".join(rule["values"])
            raise PayloadError(f"{name} must be one of {allowed}.")
        return value
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in {"true", "false"}:
            return value.lower() == "true"
        raise PayloadError(f"{name} must be true or false.")
    if kind in {"number", "int"}:
        number = _number(name, value)
        if kind == "int" and not float(number).is_integer():
            raise PayloadError(f"{name} must be a whole number.")
        if "min" in rule and number < rule["min"]:
            raise PayloadError(f"{name} is below the minimum.")
        if "max" in rule and number > rule["max"]:
            raise PayloadError(f"{name} is above the maximum of {rule['max']}.")
        if kind == "int":
            return int(number)
        if float(number).is_integer():
            return int(number)
        return float(number)
    raise PayloadError(f"Unsupported field {name}.")


def _number(name: str, value: object) -> float:
    if isinstance(value, bool) or value is None:
        raise PayloadError(f"{name} must be a number.")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and re.fullmatch(r"\d+(\.\d+)?", value.strip()):
        return float(value.strip())
    raise PayloadError(f"{name} must be a number.")
