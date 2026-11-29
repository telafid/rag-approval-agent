"""Model clients: live Ollama, and a scripted client for demo mode and tests.

Cloud calls use the native API at ``https://ollama.com/api/chat`` with
``Authorization: Bearer $OLLAMA_API_KEY``. The same API key works against the
OpenAI-compatible base ``https://ollama.com/v1``. This client stays on the
native API so local and cloud replies both expose ``prompt_eval_count`` and
``eval_count``. Structured ``format: json`` is sent only to a local model.
Ollama's cloud models do not support structured outputs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from app.config import Settings
from app.cost import is_cloud_model
from app.facts import INCIDENT
from app.parsing import parse_json
from app.policy import (
    availability_label,
    classify_request,
    deletion_payload,
    export_payload,
    plan_payload,
    refund_block_reason,
    sla_credit_usd,
)
from app.traces import TRACES

_CHUNK = re.compile(r"CHUNK id=(\S+) score=([0-9.]+) status=(\w+)")
_SEATS = re.compile(r"\b(\d+)\s+seats\b", re.I)


class ModelError(RuntimeError):
    pass


@dataclass
class LLMResult:
    content: str
    model: str
    provider: str
    via: str
    input_tokens: int
    output_tokens: int


def route_chat(settings: Settings, model: str, provider: str) -> tuple[str, dict[str, str], str]:
    if provider == "cloud":
        if not settings.ollama_api_key:
            raise ModelError(
                "OLLAMA_API_KEY is required when a node provider is cloud. "
                "Ollama Cloud is optional and billed per token. There is no free allowance."
            )
        return (
            settings.ollama_cloud_host,
            {"Authorization": f"Bearer {settings.ollama_api_key}"},
            "ollama-cloud",
        )
    if is_cloud_model(model):
        # A signed-in local daemon routes names such as gpt-oss:20b:cloud.
        # The daemon holds the login. The call is still billed by Ollama.
        return settings.ollama_host, {}, "local-daemon"
    return settings.ollama_host, {}, "local"


class OllamaLLM:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.http = client or httpx.Client(trust_env=False, timeout=settings.request_timeout_s)

    def complete(
        self,
        *,
        node: str,
        system: str,
        user: str,
        model: str,
        provider: str,
        example_id: str = "",
        json_mode: bool = False,
    ) -> LLMResult:
        del node, example_id
        host, headers, via = route_chat(self.settings, model, provider)
        body: dict = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "options": {"temperature": 0, "num_ctx": self.settings.num_ctx},
        }
        if json_mode and via == "local":
            body["format"] = "json"
        try:
            response = self.http.post(f"{host}/api/chat", json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise ModelError(
                f"Ollama is not reachable at {host}. Start it, or set DEMO_MODE=1 to replay traces."
            ) from exc
        if response.status_code >= 400:
            detail = response.text[:240].replace("\n", " ")
            raise ModelError(f"Ollama returned HTTP {response.status_code}: {detail}")
        data = response.json()
        content = ((data.get("message") or {}).get("content")) or ""
        return LLMResult(
            content=content,
            model=model,
            provider=provider,
            via=via,
            input_tokens=int(data.get("prompt_eval_count") or 0),
            output_tokens=int(data.get("eval_count") or 0),
        )

    def embed(self, texts: list[str]) -> tuple[list[list[float]], int]:
        spec = self.settings.embed
        if spec.provider == "cloud" or is_cloud_model(spec.model):
            raise ModelError(
                "Ollama Cloud has no embedding models. "
                "Keep EMBED_PROVIDER=local and EMBED_MODEL=nomic-embed-text."
            )
        host = self.settings.ollama_host
        try:
            response = self.http.post(
                f"{host}/api/embed",
                json={"model": spec.model, "input": texts},
            )
        except httpx.HTTPError as exc:
            raise ModelError(f"Embedding model is not reachable at {host}.") from exc
        if response.status_code >= 400:
            raise ModelError(f"Ollama embeddings returned HTTP {response.status_code}.")
        data = response.json()
        vectors = data.get("embeddings") or []
        if len(vectors) != len(texts):
            raise ModelError("Ollama returned the wrong number of embeddings.")
        return vectors, int(data.get("prompt_eval_count") or 0)


class ScriptedLLM:
    """Replay a recorded trace, or a small policy reading, without calling Ollama."""

    def complete(
        self,
        *,
        node: str,
        system: str,
        user: str,
        model: str,
        provider: str,
        example_id: str = "",
        json_mode: bool = False,
    ) -> LLMResult:
        del system, json_mode
        trace = TRACES.get(example_id)
        if trace and node in trace["llm"]:
            recorded_model, recorded_provider = trace["models"][node]
            input_tokens, output_tokens = trace["tokens"][node]
            return LLMResult(
                content=trace["llm"][node],
                model=recorded_model,
                provider=recorded_provider,
                via="replay",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        content = _heuristic(node, user, _request_from(user))
        return LLMResult(
            content=content,
            model=model,
            provider=provider,
            via="replay",
            input_tokens=max(1, len(user) // 4),
            output_tokens=max(1, len(content) // 4),
        )


def _request_from(user: str) -> str:
    if user.startswith("Request:\n"):
        rest = user.split("\n\n", 1)[0]
        return rest.removeprefix("Request:\n").strip()
    return user.strip()


def _relevant_ids(user: str) -> list[str]:
    found = _CHUNK.findall(user)
    if any(status == "relevant" for _, _, status in found):
        return [chunk_id for chunk_id, _, status in found if status == "relevant"]
    ranked = sorted(found, key=lambda item: float(item[1]), reverse=True)
    return [chunk_id for chunk_id, score, _ in ranked[:3] if float(score) > 0]


def _heuristic(node: str, user: str, request: str) -> str:
    intent, workspace = classify_request(request)
    if node == "classify":
        return json.dumps(
            {
                "intent": intent,
                "workspace_id": workspace,
                "summary": "Classified from the request text.",
            }
        )
    if node == "grade":
        ids = _relevant_ids(user)
        seen = [chunk_id for chunk_id, _, _ in _CHUNK.findall(user)]
        grades = [
            {
                "id": chunk_id,
                "relevant": chunk_id in ids,
                "reason": "Kept for the decision." if chunk_id in ids else "Not needed.",
            }
            for chunk_id in seen
        ]
        return json.dumps({"grades": grades})
    if node == "reason":
        return (
            f"The request looks like {intent} for {workspace or 'an unnamed workspace'}. "
            "The demo is using the offline policy reading because no model is in the loop."
        )
    if node == "propose":
        return json.dumps(_heuristic_proposal(request, _relevant_ids(user)))
    if node == "respond":
        return user
    return "{}"


def _heuristic_proposal(request: str, citations: list[str]) -> dict:
    intent, workspace = classify_request(request)
    if intent == "sla_credit":
        amount = sla_credit_usd(workspace)
        if not amount:
            return _decline(
                workspace,
                "No Business SLA credit is due for this workspace.",
                citations,
            )
        return {
            "tool": "issue_sla_credit",
            "payload": {
                "workspace_id": workspace,
                "amount_usd": amount,
                "period": INCIDENT["period"],
                "reason": (
                    f"{INCIDENT['id']}: availability {availability_label()} percent "
                    "on the Business plan."
                ),
            },
            "citations": citations,
            "rationale": (
                f"Availability {availability_label()} percent falls in the 10 percent band. "
                f"The credit is USD {amount}."
            ),
        }
    if intent == "account_deletion":
        payload = deletion_payload(workspace)
        if payload is None:
            return _decline(workspace, "That workspace is not in the directory.", citations)
        return {
            "tool": "schedule_account_deletion",
            "payload": payload,
            "citations": citations,
            "rationale": "Schedule the 30 day grace period. Do not purge before approval.",
        }
    if intent == "refund":
        block = refund_block_reason(workspace)
        if block:
            return _decline(workspace, block, citations)
        return {
            "tool": "issue_refund",
            "payload": {
                "workspace_id": workspace,
                "amount_usd": 1200,
                "reason": "Annual plan is still inside the 14 day refund window.",
            },
            "citations": citations,
            "rationale": (
                "The charge is inside the 14 day window, so a full refund can be recorded."
            ),
        }
    if intent == "plan_change":
        seats = 6
        match = _SEATS.search(request)
        if match:
            seats = int(match.group(1))
        plan = "business" if "business" in request.lower() else "team"
        payload, error = plan_payload(workspace, plan=plan, seats=seats)
        if error or payload is None:
            return _decline(workspace, error or "Plan change is not allowed.", citations)
        return {
            "tool": "change_plan",
            "payload": payload,
            "citations": citations,
            "rationale": f"Record a move to {plan} with {seats} seats. Billing prorates later.",
        }
    if intent == "data_export":
        include_versions = "version" in request.lower() and "without" not in request.lower()
        payload, error = export_payload(workspace, "markdown", include_versions)
        if error or payload is None:
            return _decline(workspace, error or "Export is not allowed.", citations)
        return {
            "tool": "create_export",
            "payload": payload,
            "citations": citations,
            "rationale": "Record a Markdown export of current pages. The link lives 24 hours.",
        }
    return _decline(
        workspace,
        "No side-effecting action is grounded in this request.",
        citations,
    )


def _decline(workspace: str | None, reason: str, citations: list[str]) -> dict:
    return {
        "tool": "decline_request",
        "payload": {"workspace_id": workspace or "NONE", "reason": reason[:500]},
        "citations": citations,
        "rationale": reason[:500],
    }


def probe_ollama(host: str, timeout: float = 0.6) -> bool:
    try:
        response = httpx.get(f"{host}/api/tags", timeout=timeout, trust_env=False)
    except httpx.HTTPError:
        return False
    return response.status_code == 200


def parse_model_json(text: str) -> dict:
    return parse_json(text)
