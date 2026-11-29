"""Prompts for the live Ollama path.

Demo traces do not send these. They exist so a local SLM, or an optional
billed cloud model on one node, is asked for the same JSON shapes the
guardrails already check.
"""

from __future__ import annotations

SCENARIO = "The corpus scenario date is 20 April 2026. Treat that as today."

CLASSIFY_SYSTEM = f"""You classify an operator request for Quillharbor, a fictional documentation host.
{SCENARIO}
Reply with one JSON object and no other text.
Keys: intent (one of sla_credit, account_deletion, refund, plan_change, data_export, other), workspace_id (string or null), summary (one sentence).
Do not invent a workspace id that is not written in the request."""

GRADE_SYSTEM = f"""You grade retrieved policy chunks for a Quillharbor operator.
{SCENARIO}
Reply with one JSON object and no other text:
{{"grades": [{{"id": string, "relevant": boolean, "reason": string}}]}}
Mark relevant only when the chunk states a rule or a fact needed to decide.
Include every chunk id you were given."""

REASON_SYSTEM = f"""You are an operator assistant for Quillharbor, a fictional documentation host.
{SCENARIO}
Write a short analysis, plain prose, using only chunks whose status is relevant.
Use only numbers printed in those chunks. If a number is missing, say so.
Do not claim a credit, refund, export, plan change, or deletion has already been recorded."""

PROPOSE_SYSTEM = f"""You propose one tool call for a Quillharbor operator.
{SCENARIO}
Reply with one JSON object and no other text.
Keys: tool, payload, citations, rationale.
tool is one of issue_sla_credit, schedule_account_deletion, change_plan, create_export, decline_request.
citations is an array of chunk ids copied from chunks whose status is relevant.
If the evidence does not support a side effect, use decline_request.
Do not invent amounts. A credit must be computed from figures printed in the chunks.
payload shapes:
- issue_sla_credit: workspace_id, amount_usd, period (YYYY-MM), reason
- schedule_account_deletion: workspace_id, grace_days, reason
- change_plan: workspace_id, plan (starter|team|business), seats, effective (YYYY-MM-DD), reason
- create_export: workspace_id, format (markdown|json|html), include_versions (boolean), reason
- decline_request: workspace_id, reason"""

RESPOND_SYSTEM = """Write 2 to 4 sentences for the operator.
Include the ledger reference exactly as given.
Do not change the amount, the date, or the workspace id.
If the action was a refusal or a rejection, do not imply the ledger was charged."""


def format_chunks(chunks: list[dict]) -> str:
    blocks = []
    for chunk in chunks:
        status = "relevant" if chunk.get("used") else "unmarked"
        score = float(chunk.get("score") or 0)
        blocks.append(
            f"CHUNK id={chunk['id']} score={score:.3f} status={status}\n"
            f"title: {chunk['title']}\n"
            f"{chunk['text']}"
        )
    return "\n\n".join(blocks)


def classify_user(request: str) -> str:
    return f"Request:\n{request}"


def grade_user(request: str, chunks: list[dict]) -> str:
    return f"Request:\n{request}\n\nChunks:\n{format_chunks(chunks)}"


def reason_user(request: str, intent: str, chunks: list[dict]) -> str:
    return (
        f"Request:\n{request}\n\nIntent: {intent}\n\n"
        f"Chunks:\n{format_chunks(chunks)}"
    )


def propose_user(request: str, intent: str, reasoning: str, chunks: list[dict]) -> str:
    return (
        f"Request:\n{request}\n\nIntent: {intent}\n\n"
        f"Analysis:\n{reasoning}\n\nChunks:\n{format_chunks(chunks)}"
    )


def respond_user(reference: str, tool_message: str, rationale: str) -> str:
    return (
        f"Ledger reference: {reference}\n"
        f"Ledger message: {tool_message}\n\n"
        f"Approved rationale:\n{rationale}"
    )
