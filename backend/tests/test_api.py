"""HTTP checkpoint: invalid edits stay on the pause, reject never calls the tool."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.main import create_app
from app.traces import TRACES


def _client(monkeypatch) -> TestClient:
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("DEMO_PACE", "0")
    return TestClient(create_app())


def _wait(client: TestClient, run_id: str, wanted: set[str]) -> dict:
    last = {}
    for _ in range(50):
        last = client.get(f"/api/runs/{run_id}").json()
        if last["status"] in wanted:
            return last
        time.sleep(0.05)
    raise AssertionError(last)


def test_health_is_demo_without_ollama(monkeypatch):
    with _client(monkeypatch) as client:
        health = client.get("/api/health").json()
        assert health["mode"] == "demo"
        config = client.get("/api/config").json()
        assert "ollama_api_key" not in config
        assert config["cloud_has_free_tier"] is False
        assert config["nodes"]["reason"]["model"] == "qwen3:4b"
        assert config["embed"]["model"] == "nomic-embed-text"
        examples = client.get("/api/examples").json()["examples"]
        assert any(item["id"] == "sla-credit" for item in examples)


def test_edit_is_rejected_then_reject_skips_the_tool(monkeypatch):
    with _client(monkeypatch) as client:
        started = client.post(
            "/api/runs",
            json={"request": TRACES["sla-credit"]["request"], "example_id": "sla-credit"},
        )
        assert started.status_code == 200
        run_id = started.json()["run_id"]
        paused = _wait(client, run_id, {"awaiting_approval"})
        assert paused["tool_called"] is False
        bad = client.post(
            f"/api/runs/{run_id}/decision",
            json={
                "action": "edit",
                "payload": {
                    "workspace_id": "ACME-123",
                    "amount_usd": 90000,
                    "period": "2026-03",
                    "reason": "This amount is outside the cap.",
                },
            },
        )
        assert bad.status_code == 422
        still = client.get(f"/api/runs/{run_id}").json()
        assert still["status"] == "awaiting_approval"
        rejected = client.post(
            f"/api/runs/{run_id}/decision",
            json={"action": "reject", "reason": "Hold the credit."},
        )
        assert rejected.status_code == 200
        done = _wait(client, run_id, {"rejected", "error"})
        assert done["status"] == "rejected"
        assert done["tool_called"] is False
        assert "Stopped before any tool ran" in done["response"]


def test_auto_mode_without_a_daemon_selects_demo(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "auto")
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")
    app = create_app()
    assert app.state.manager.mode == "demo"


def test_forced_demo_does_not_probe_even_a_cloud_host(monkeypatch):
    calls: list[str] = []

    def record(host: str, timeout: float = 0.6) -> bool:
        calls.append(host)
        return True

    monkeypatch.setattr("app.main.probe_ollama", record)
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("OLLAMA_HOST", "https://ollama.com")
    app = create_app()
    assert app.state.manager.mode == "demo"
    assert app.state.ollama_reachable is False
    assert calls == []
