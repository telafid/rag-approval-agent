"""Graph, guardrails, retrieval, cost, and the Ollama client shape."""

from __future__ import annotations

import json
import re
from dataclasses import replace

import httpx
import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.config import load_settings
from app.corpus import load_docs
from app.cost import cost_usd, is_billed
from app.engine import Engine
from app.facts import SCENARIO_DATE
from app.graph import build_graph
from app.guardrails import PayloadError, apply_guardrails, validate_payload
from app.llm import OllamaLLM, ScriptedLLM, route_chat
from app.policy import claim_age_days, refund_block_reason, sla_credit_usd
from app.rag import Retriever, TfidfIndex
from app.traces import TRACES


def _engine(llm=None):
    settings = load_settings()
    docs = load_docs()
    retriever = Retriever(docs, settings, client=None, force_tfidf=True)
    return Engine(settings, llm or ScriptedLLM(), retriever, MemorySaver()), settings


def _run(
    request: str,
    *,
    example_id: str = "",
    decision: dict | None = None,
    llm=None,
    demo: bool = True,
):
    engine, _settings = _engine(llm)
    events: list[dict] = []
    calls: list[dict] = []
    outcome = engine.run(
        request=request,
        example_id=example_id,
        demo=demo,
        pace=0,
        emit=events.append,
        calls=calls,
        thread_id="test",
        decision=decision,
    )
    return outcome, events, calls


def test_sla_math_matches_the_policy_text():
    assert sla_credit_usd("ACME-123") == 40
    assert claim_age_days() == 20
    assert SCENARIO_DATE.isoformat() == "2026-04-20"
    docs = {doc["id"]: doc["text"] for doc in load_docs()}
    assert "99.677" in docs["uptime-2026-03"]
    assert "USD 400" in docs["workspace-directory"]
    assert "40 days" in docs["refunds"]
    assert "30 days" in docs["account-deletion"]
    assert len(docs) >= 10
    joined = "\n".join(docs.values())
    for banned in ("Amazon", "Google", "Microsoft", "Salesforce", "Stripe"):
        assert banned not in joined
    assert "@" in joined
    assert all(address.endswith(".example") for address in _emails(joined))


def _emails(text: str) -> list[str]:
    return re.findall(r"[\w.+-]+@[\w.-]+\.example", text)


def test_recorded_sla_run_pauses_before_the_ledger():
    request = TRACES["sla-credit"]["request"]
    outcome, events, calls = _run(request, example_id="sla-credit", decision=None)
    assert outcome.status == "paused"
    assert calls == []
    assert outcome.proposal["tool"] == "issue_sla_credit"
    assert outcome.proposal["payload"]["amount_usd"] == 40
    assert outcome.proposal["side_effect"] is True
    assert "sla-credits" in outcome.proposal["citations"]
    types = [event["type"] for event in events]
    assert "approval_required" in types
    assert "run_finished" not in types
    ended_execute = [
        event
        for event in events
        if event.get("node") == "execute" and event["type"] == "node_end"
    ]
    assert ended_execute == []
    usages = outcome.state["usages"]
    assert usages
    assert all(item["cost_usd"] == 0 for item in usages)
    models = {item["model"] for item in usages}
    assert {"qwen3:4b", "granite3.2:2b", "llama3.2:3b", "gemma3:4b"} <= models


def test_approve_executes_the_credit_once():
    request = TRACES["sla-credit"]["request"]
    outcome, _events, calls = _run(
        request,
        example_id="sla-credit",
        decision={"action": "approve"},
    )
    assert outcome.status == "finished"
    assert len(calls) == 1
    assert calls[0]["tool"] == "issue_sla_credit"
    assert calls[0]["payload"]["amount_usd"] == 40
    assert "40.00" in outcome.tool_result["message"]
    assert "edited" not in outcome.response


def test_edit_replaces_the_amount_and_reject_skips_the_tool():
    request = TRACES["sla-credit"]["request"]
    edited = {
        "workspace_id": "ACME-123",
        "amount_usd": 25,
        "period": "2026-03",
        "reason": "Operator lowered the March credit after review.",
    }
    outcome, _events, calls = _run(
        request,
        example_id="sla-credit",
        decision={"action": "edit", "payload": edited},
    )
    assert len(calls) == 1
    assert calls[0]["payload"]["amount_usd"] == 25
    assert "25.00" in outcome.response
    assert "edited" in outcome.response

    rejected, events, rejected_calls = _run(
        request,
        example_id="sla-credit",
        decision={"action": "reject", "reason": "Not this month."},
    )
    assert rejected_calls == []
    assert rejected.tool_result is None
    assert "Stopped before any tool ran" in rejected.response
    assert any(event["type"] == "node_skip" and event["node"] == "execute" for event in events)


def test_ungrounded_side_effect_is_rewritten_before_approval():
    raw = {
        "tool": "issue_sla_credit",
        "payload": {
            "workspace_id": "ACME-123",
            "amount_usd": 40,
            "period": "2026-03",
            "reason": "A credit that does not cite the SLA policy.",
        },
        "citations": ["security-incidents"],
        "rationale": "Wrong document.",
    }
    chunks = [
        {"id": "sla-credits", "used": True},
        {"id": "security-incidents", "used": False},
    ]
    proposal = apply_guardrails(raw, chunks)
    assert proposal["tool"] == "decline_request"
    assert proposal["rewritten"] is True
    assert proposal["side_effect"] is False


def test_payload_caps_and_cloud_suffix_billing():
    with pytest.raises(PayloadError):
        validate_payload(
            "issue_sla_credit",
            {
                "workspace_id": "ACME-123",
                "amount_usd": 90000,
                "period": "2026-03",
                "reason": "Far too large for this policy.",
            },
            reject_unknown=True,
        )
    assert is_billed("qwen3:4b", "local") is False
    assert is_billed("gpt-oss:20b", "cloud") is True
    assert is_billed("gpt-oss:20b:cloud", "local") is True
    assert is_billed("gpt-oss:20b:CLOUD", "local") is True
    assert is_billed("gpt-oss:20b:cloud ", "local") is True
    assert is_billed("gpt-oss:20b-cloud", "local") is True
    assert is_billed("gpt-oss:20b:latest-cloud", "local") is True
    assert cost_usd(False, 1800, 320, 0.10, 0.40) == 0
    assert cost_usd(True, 1800, 320, 0.10, 0.40) == pytest.approx(0.000308)


def test_respond_keeps_billed_usage_when_the_reference_is_missing():
    class OmitReference(ScriptedLLM):
        def complete(self, **kwargs):
            result = super().complete(**kwargs)
            if kwargs["node"] == "respond":
                result.content = "Recorded, without the ledger reference."
                result.model = "gpt-oss:20b"
                result.provider = "cloud"
                result.via = "ollama-cloud"
                result.input_tokens = 1800
                result.output_tokens = 320
            return result

    request = TRACES["sla-credit"]["request"]
    outcome, _events, _calls = _run(
        request,
        decision={"action": "approve"},
        llm=OmitReference(),
        demo=False,
    )
    respond = [row for row in outcome.state["usages"] if row["node"] == "respond"]
    assert len(respond) == 1
    assert respond[0]["cost_usd"] == pytest.approx(0.000308)
    assert respond[0]["provider"] == "cloud"
    assert "QH-" in outcome.response
    assert "without the ledger" not in outcome.response


def test_hybrid_trace_bills_only_the_cloud_node():
    request = TRACES["hybrid-export"]["request"]
    outcome, _events, calls = _run(
        request,
        example_id="hybrid-export",
        decision={"action": "approve"},
    )
    assert calls[0]["tool"] == "create_export"
    assert calls[0]["payload"]["include_versions"] is False
    usages = outcome.state["usages"]
    cloud = [item for item in usages if item["provider"] == "cloud"]
    local = [item for item in usages if item["provider"] == "local"]
    assert len(cloud) == 1
    assert cloud[0]["model"] == "gpt-oss:20b"
    assert cloud[0]["node"] == "reason"
    assert cloud[0]["via"] == "replay"
    assert cloud[0]["cost_usd"] == pytest.approx(0.000308)
    assert local
    assert all(item["cost_usd"] == 0 for item in local)


def test_refund_example_declines_and_custom_request_still_pauses():
    request = TRACES["refund-window"]["request"]
    outcome, _events, calls = _run(
        request,
        example_id="refund-window",
        decision={"action": "approve"},
    )
    assert outcome.proposal["tool"] == "decline_request"
    assert calls[0]["tool"] == "decline_request"
    assert "40 days" in refund_block_reason("PINE-14")

    custom, _events, custom_calls = _run(
        "What SLA credit should we issue for downtime on workspace ACME-123 in March 2026?",
        decision=None,
    )
    assert custom.status == "paused"
    assert custom_calls == []
    assert custom.proposal["tool"] in {"issue_sla_credit", "decline_request"}


def test_fenced_json_still_classifies():
    class Fenced(ScriptedLLM):
        def complete(self, **kwargs):
            result = super().complete(**kwargs)
            if kwargs["node"] == "classify":
                result.content = "```json\n" + result.content + "\n```"
            return result

    request = TRACES["sla-credit"]["request"]
    outcome, _events, _calls = _run(request, example_id="sla-credit", decision=None, llm=Fenced())
    assert outcome.state["intent"] == "sla_credit"
    assert outcome.state["workspace_id"] == "ACME-123"


def test_execute_is_only_reachable_through_approval():
    graph = build_graph(MemorySaver())
    edges = {(edge.source, edge.target) for edge in graph.get_graph().edges}
    assert ("propose", "approval") in edges
    assert ("approval", "execute") in edges
    assert ("propose", "execute") not in edges


def test_retrieval_prefers_the_sla_policy():
    index = TfidfIndex(load_docs())
    hits = index.search(
        "What SLA credit should we issue for downtime on workspace ACME-123 in March 2026?",
        k=20,
    )
    ids = [hit["id"] for hit in hits]
    assert ids.index("sla-credits") < 3
    assert ids.index("sla-credits") < ids.index("subprocessors")


def test_ollama_routes_and_request_shape():
    settings = load_settings()
    host, headers, via = route_chat(settings, "qwen3:4b", "local")
    assert host == "http://localhost:11434"
    assert headers == {}
    assert via == "local"

    cloud_settings = replace(load_settings(), ollama_api_key="test-key")
    host, headers, via = route_chat(cloud_settings, "gpt-oss:20b", "cloud")
    assert host == "https://ollama.com"
    assert headers["Authorization"] == "Bearer test-key"
    assert via == "ollama-cloud"

    host, headers, via = route_chat(settings, "gpt-oss:20b:cloud", "local")
    assert host == "http://localhost:11434"
    assert headers == {}
    assert via == "local-daemon"
    assert is_billed("gpt-oss:20b:cloud", "local")

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": "{\"intent\": \"other\"}"},
                "prompt_eval_count": 12,
                "eval_count": 4,
            },
        )

    client = OllamaLLM(cloud_settings, httpx.Client(transport=httpx.MockTransport(handler)))
    result = client.complete(
        node="classify",
        system="sys",
        user="hello",
        model="gpt-oss:20b",
        provider="cloud",
        json_mode=True,
    )
    assert captured["url"] == "https://ollama.com/api/chat"
    assert captured["auth"] == "Bearer test-key"
    assert "format" not in captured["body"]
    assert result.input_tokens == 12
    assert result.via == "ollama-cloud"

    local_captured: dict = {}

    def local_handler(request: httpx.Request) -> httpx.Response:
        local_captured["body"] = json.loads(request.content.decode())
        local_captured["auth"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            json={"message": {"content": "{}"}, "prompt_eval_count": 1, "eval_count": 1},
        )

    local = OllamaLLM(settings, httpx.Client(transport=httpx.MockTransport(local_handler)))
    local.complete(
        node="classify",
        system="sys",
        user="hello",
        model="qwen3:4b",
        provider="local",
        json_mode=True,
    )
    assert local_captured["body"]["format"] == "json"
    assert local_captured["auth"] is None

    with pytest.raises(Exception, match="OLLAMA_API_KEY"):
        route_chat(settings, "gpt-oss:20b", "cloud")
