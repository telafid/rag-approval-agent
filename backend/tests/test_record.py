"""Recording stays on local Ollama and round-trips into the replay file."""

from __future__ import annotations

import json

import httpx
import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.config import load_settings
from app.corpus import load_docs
from app.engine import Engine
from app.llm import LLMResult, ScriptedLLM
from app.record import (
    CaptureLLM,
    RecordError,
    assert_local_target,
    ensure_models,
    hardware_note,
    record_one,
    recording_settings,
    run_record,
    trace_from_capture,
    wsl_hint,
)
from app.trace_store import dump_payload, merge_recorded, normalize_trace, write_recorded
from app.traces import TRACES, scripted_catalog

CHAT = ("classify", "grade", "reason", "propose")


class _Retriever:
    def __init__(self, ids: list[str]) -> None:
        docs = {doc["id"]: doc for doc in load_docs()}
        self.chunks = [
            {**docs[doc_id], "score": round(0.9 - index * 0.05, 3), "used": False}
            for index, doc_id in enumerate(ids)
        ]

    def search(self, request: str, example_id: str, demo: bool, k: int = 5):
        del request, example_id, demo, k
        meta = {
            "model": "nomic-embed-text",
            "provider": "local",
            "via": "local",
            "input_tokens": 22,
            "output_tokens": 0,
        }
        return list(self.chunks), meta


def _engine(ids: list[str]) -> tuple[Engine, CaptureLLM]:
    settings = recording_settings("http://127.0.0.1:11434", "qwen3:4b", "nomic-embed-text")
    capture = CaptureLLM(ScriptedLLM())
    engine = Engine(settings, capture, _Retriever(ids), MemorySaver())
    return engine, capture


def test_recording_refuses_cloud_targets(monkeypatch, tmp_path):
    with pytest.raises(RecordError, match="local only"):
        assert_local_target("https://ollama.com", "qwen3:4b", "nomic-embed-text")
    for host in ("https://ollama。com", "https://ollama．com", "https://ollama｡com"):
        with pytest.raises(RecordError, match="local only"):
            assert_local_target(host, "qwen3:4b", "nomic-embed-text")
    for name in (
        "gpt-oss:20b:cloud",
        "gpt-oss:20b:CLOUD",
        "gpt-oss:20b:cloud ",
        "gpt-oss:20b:cloud\n",
        "gpt-oss:20b-cloud",
        "gpt-oss:20b:latest-cloud",
    ):
        with pytest.raises(RecordError, match="cloud model"):
            assert_local_target("http://127.0.0.1:11434", name, "nomic-embed-text")
    with pytest.raises(RecordError, match="cloud model"):
        assert_local_target("http://127.0.0.1:11434", "qwen3:4b", "nomic-embed-text:cloud")

    def refuse_probe(host: str, timeout: float = 0.6) -> bool:
        raise AssertionError(host)

    monkeypatch.setattr("app.record.probe_ollama", refuse_probe)
    with pytest.raises(RecordError, match="local only"):
        run_record(
            host="https://ollama。com",
            chat_model="qwen3:4b",
            embed_model="nomic-embed-text",
            hardware="test",
            output=tmp_path / "recorded.json",
        )


def test_recording_settings_ignore_cloud_env(monkeypatch):
    monkeypatch.setenv("OLLAMA_API_KEY", "secret")
    monkeypatch.setenv("NODE_REASON_PROVIDER", "cloud")
    monkeypatch.setenv("NODE_REASON_MODEL", "gpt-oss:20b")
    settings = recording_settings("http://127.0.0.1:11434/", "llama3.2:3b", "nomic-embed-text")
    assert settings.ollama_api_key == ""
    assert settings.ollama_host == "http://127.0.0.1:11434"
    assert settings.embed.model == "nomic-embed-text"
    assert settings.embed.provider == "local"
    assert {spec.model for spec in settings.nodes.values()} == {"llama3.2:3b"}
    assert {spec.provider for spec in settings.nodes.values()} == {"local"}


def test_wsl_hint_points_at_the_windows_host():
    hint = wsl_hint(
        "Linux version 6.6.87.2-microsoft-standard-WSL2",
        "nameserver 172.22.32.1\n",
    )
    assert "172.22.32.1" in hint
    assert "0.0.0.0:11434" in hint
    assert wsl_hint("Linux version 6.8.0", "nameserver 8.8.8.8") == ""


def test_hardware_note_keeps_an_explicit_note():
    assert hardware_note("WSL2 Ubuntu, NVIDIA RTX 4090") == "WSL2 Ubuntu, NVIDIA RTX 4090"


def test_cloud_tag_does_not_supply_the_local_digest():
    pulled: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/pull":
            pulled.append(json.loads(request.content.decode())["name"])
            return httpx.Response(200, text='{"status": "success"}\n')
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": "qwen3:4b:cloud", "digest": "sha256:fromcloud"},
                    {"name": "qwen3:4b", "digest": "sha256:reallocal"},
                    {"name": "nomic-embed-text:latest", "digest": "sha256:embed"},
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    digests = ensure_models(client, "http://127.0.0.1:11434", ["qwen3:4b", "nomic-embed-text"])
    assert pulled == []
    assert digests == {"qwen3:4b": "sha256:reallocal", "nomic-embed-text": "sha256:embed"}


def test_only_a_cloud_tag_still_pulls_the_local_model():
    state = {"pulled": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/pull":
            assert json.loads(request.content.decode())["name"] == "qwen3:4b"
            state["pulled"] = True
            return httpx.Response(200, text='{"status": "success"}\n')
        models = [{"name": "qwen3:4b:cloud", "digest": "sha256:fromcloud"}]
        if state["pulled"]:
            models.append({"name": "qwen3:4b", "digest": "sha256:reallocal"})
        return httpx.Response(200, json={"models": models})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    digests = ensure_models(client, "http://127.0.0.1:11434", ["qwen3:4b"])
    assert state["pulled"] is True
    assert digests == {"qwen3:4b": "sha256:reallocal"}


def test_pulls_a_missing_local_model_and_keeps_the_digest():
    state = {"pulled": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/pull":
            body = json.loads(request.content.decode())
            assert body["name"] == "qwen3:4b"
            state["pulled"] = True
            return httpx.Response(200, text='{"status": "pulling"}\n{"status": "success"}\n')
        models = [{"name": "nomic-embed-text:latest", "digest": "sha256:embed"}]
        if state["pulled"]:
            models.insert(0, {"name": "qwen3:4b", "digest": "sha256:chat"})
        return httpx.Response(200, json={"models": models})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    digests = ensure_models(client, "http://127.0.0.1:11434", ["qwen3:4b", "nomic-embed-text"])
    assert state["pulled"] is True
    assert digests == {"qwen3:4b": "sha256:chat", "nomic-embed-text": "sha256:embed"}


def test_scripted_decisions_cover_approve_edit_and_reject(monkeypatch):
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    cases = {
        "sla-credit": ["sla-credits", "uptime-2026-03", "workspace-directory"],
        "account-deletion": ["account-deletion", "workspace-directory", "retention"],
        "refund-window": ["refunds", "workspace-directory", "seat-billing"],
        "plan-upgrade": ["plan-changes", "workspace-directory", "seat-billing"],
    }
    catalog = scripted_catalog()
    recorded = []
    for example_id, ids in cases.items():
        engine, capture = _engine(ids)
        trace = record_one(engine, capture, catalog[example_id], embed_model="nomic-embed-text")
        recorded.append(trace)
    by_id = {trace["id"]: trace for trace in recorded}
    assert by_id["sla-credit"]["provenance"]["decision"]["action"] == "approve"
    edit = by_id["account-deletion"]["provenance"]["decision"]
    assert edit["action"] == "edit"
    assert edit["payload"]["grace_days"] == 45
    assert by_id["refund-window"]["provenance"]["decision"]["action"] == "reject"
    assert by_id["plan-upgrade"]["provenance"]["decision"]["action"] == "approve"
    assert all(model == "qwen3:4b" for model, _provider in by_id["sla-credit"]["models"].values())

    payload = dump_payload(
        recorded,
        recorded_at="2026-11-29",
        hardware_note="WSL2 Ubuntu, NVIDIA RTX 4090",
        model_digests={"qwen3:4b": "sha256:chat", "nomic-embed-text": "sha256:embed"},
        chat_model="qwen3:4b",
        embed_model="nomic-embed-text",
        ollama_host="http://127.0.0.1:11434",
    )
    payload["traces"].append(
        {
            "id": "hybrid-export",
            "hybrid": True,
            "models": {"reason": ["qwen3:4b", "local"]},
        }
    )
    merged = merge_recorded(scripted_catalog(), payload)
    assert merged["sla-credit"]["origin"] == "recorded"
    assert merged["sla-credit"]["provenance"]["label"] == "recorded from real local runs"
    assert merged["sla-credit"]["provenance"]["hardware_note"].startswith("WSL2")
    assert merged["sla-credit"]["provenance"]["model_digests"]["qwen3:4b"] == "sha256:chat"
    assert merged["hybrid-export"]["origin"] == "scripted"
    assert merged["hybrid-export"]["models"]["reason"] == ("gpt-oss:20b", "cloud")
    assert "scripted hybrid" in merged["hybrid-export"]["provenance"]["label"]

    saved = dict(TRACES)
    try:
        TRACES.clear()
        TRACES.update(merged)
        from app.engine import Engine as LiveEngine

        settings = load_settings()
        live = LiveEngine(settings, ScriptedLLM(), _Retriever(cases["sla-credit"]), MemorySaver())
        outcome = live.run(
            request=merged["sla-credit"]["request"],
            example_id="sla-credit",
            demo=True,
            pace=0,
            emit=lambda _event: None,
            calls=[],
            thread_id="replay",
        )
    finally:
        TRACES.clear()
        TRACES.update(saved)
    assert outcome.status == "paused"
    assert outcome.proposal["tool"] == "issue_sla_credit"
    assert outcome.proposal["payload"]["amount_usd"] == 40


def test_tfidf_fallback_is_not_saved_as_a_real_run():
    engine, capture = _engine(["sla-credits", "uptime-2026-03", "workspace-directory"])
    example = scripted_catalog()["sla-credit"]
    held: dict = {}
    events: list[dict] = []
    engine.run(
        request=example["request"],
        example_id="",
        demo=False,
        pace=0,
        emit=events.append,
        calls=[],
        thread_id="tfidf",
        on_pause=lambda proposal: held.update(proposal=proposal),
        decision_provider=lambda: {"action": "approve"},
    )
    for event in events:
        if event.get("node") == "retrieve" and event.get("type") == "node_end":
            event["usage"]["model"] = "tfidf"
            event["usage"]["via"] = "tfidf"
    with pytest.raises(RecordError, match="TF-IDF"):
        trace_from_capture(
            example,
            capture=capture,
            events=events,
            decision={"action": "approve"},
            embed_model="nomic-embed-text",
        )


def test_capture_refuses_a_disguised_cloud_name():
    example = scripted_catalog()["sla-credit"]
    capture = CaptureLLM(ScriptedLLM())
    for node in CHAT:
        capture.calls[node] = LLMResult(
            content="{}",
            model="gpt-oss:20b:CLOUD",
            provider="local",
            via="local",
            input_tokens=1,
            output_tokens=1,
        )
    events = [
        {
            "type": "chunks",
            "chunks": [{"id": "sla-credits", "score": 0.9}],
        },
        {
            "type": "node_end",
            "node": "retrieve",
            "usage": {"model": "nomic-embed-text", "via": "local", "input_tokens": 4},
        },
    ]
    with pytest.raises(RecordError, match="Ollama Cloud"):
        trace_from_capture(
            example,
            capture=capture,
            events=events,
            decision={"action": "approve"},
            embed_model="nomic-embed-text",
        )


def test_normalize_rejects_a_cloud_node():
    raw = {
        "id": "sla-credit",
        "request": "x",
        "models": {node: ["gpt-oss:20b", "cloud"] for node in CHAT},
        "tokens": {node: [1, 1] for node in CHAT},
        "llm": {node: "{}" for node in CHAT},
        "retrieval": [{"id": "sla-credits", "score": 0.5}],
        "embed": {"model": "nomic-embed-text", "provider": "local", "input_tokens": 1},
    }
    with pytest.raises(Exception, match="local model"):
        normalize_trace(raw, {})


def test_write_roundtrip_marks_the_file(tmp_path):
    trace = {
        "id": "sla-credit",
        "title": "SLA credit",
        "blurb": "Issue a credit.",
        "request": "hello",
        "hybrid": False,
        "origin": "recorded",
        "models": {node: ("qwen3:4b", "local") for node in CHAT},
        "tokens": {node: (3, 4) for node in CHAT},
        "embed": {"model": "nomic-embed-text", "provider": "local", "input_tokens": 9},
        "delays_ms": {"classify": 10},
        "retrieval": [{"id": "sla-credits", "score": 0.8}],
        "llm": {node: "{}" for node in CHAT},
        "provenance": {"decision": {"action": "approve"}},
    }
    payload = dump_payload(
        [trace],
        recorded_at="2026-11-29",
        hardware_note="lab gpu",
        model_digests={"qwen3:4b": "sha256:abc"},
        chat_model="qwen3:4b",
        embed_model="nomic-embed-text",
        ollama_host="http://127.0.0.1:11434",
    )
    path = tmp_path / "recorded_traces.json"
    write_recorded(path, payload)
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["label"] == "recorded from real local runs"
    assert loaded["recorded_at"] == "2026-11-29"
    assert loaded["hardware_note"] == "lab gpu"
    assert loaded["model_digests"]["qwen3:4b"] == "sha256:abc"
    merged = merge_recorded(scripted_catalog(), loaded)
    assert merged["sla-credit"]["provenance"]["label"] == "recorded from real local runs"


def test_cloud_completion_is_not_replayable():
    example = scripted_catalog()["sla-credit"]
    capture = CaptureLLM(ScriptedLLM())
    capture.calls["classify"] = LLMResult("{}", "gpt-oss:20b", "cloud", "ollama-cloud", 1, 1)
    with pytest.raises(RecordError, match="Ollama Cloud"):
        trace_from_capture(
            example,
            capture=capture,
            events=[],
            decision={"action": "approve"},
            embed_model="nomic-embed-text",
        )
