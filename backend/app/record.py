"""Record demo traces from a local Ollama daemon.

This path never calls Ollama Cloud. Every chat node uses one local model,
embeddings stay on a local embedding model, and the hybrid example is left
as the scripted trace.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
from langgraph.checkpoint.memory import MemorySaver

from app.config import NODE_NAMES, ModelSpec, load_settings
from app.corpus import load_docs
from app.cost import is_cloud_model
from app.engine import Engine
from app.guardrails import PayloadError
from app.llm import LLMResult, OllamaLLM, probe_ollama
from app.rag import Retriever
from app.trace_store import RECORDED_PATH, dump_payload, write_recorded
from app.traces import DEFAULT_DELAYS_MS, scripted_catalog

CHAT_NODES = ("classify", "grade", "reason", "propose")
DECISION_KINDS = {
    "sla-credit": "approve",
    "account-deletion": "edit",
    "refund-window": "reject",
    "plan-upgrade": "approve",
}


class RecordError(RuntimeError):
    pass


class CaptureLLM:
    """Remember each live completion so it can be replayed later."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.calls: dict[str, LLMResult] = {}

    def complete(self, **kwargs) -> LLMResult:
        result = self.inner.complete(**kwargs)
        self.calls[kwargs["node"]] = result
        return result

    def embed(self, texts: list[str]) -> tuple[list[list[float]], int]:
        return self.inner.embed(texts)


def request_host(host: str) -> str:
    """Hostname httpx will actually dial, after Unicode dots fold to ASCII."""
    raw = host.strip()
    if "://" not in raw:
        raw = f"http://{raw}"
    try:
        parsed = httpx.URL(raw)
    except httpx.InvalidURL as exc:
        raise RecordError(f"OLLAMA_HOST is not a valid URL: {host}") from exc
    return (parsed.host or "").strip().lower().rstrip(".")


def assert_local_target(host: str, chat_model: str, embed_model: str) -> None:
    name = request_host(host)
    if name == "ollama.com" or name.endswith(".ollama.com"):
        raise RecordError(
            "Recording is local only. Point OLLAMA_HOST at a local daemon, not Ollama Cloud."
        )
    for model in (chat_model, embed_model):
        if is_cloud_model(model):
            raise RecordError(
                f"{model.strip()} is a cloud model name. Recording never calls Ollama Cloud."
            )


def model_installed(models: list[dict], wanted: str) -> bool:
    return find_model(models, wanted) is not None


def _local_tag(tag: object, wanted: str) -> str | None:
    if not isinstance(tag, str) or is_cloud_model(tag):
        return None
    if tag == wanted:
        return "exact"
    # Ollama lists an untagged name as name:latest. A longer tag such as
    # qwen3:4b:cloud shares the prefix and is a different model.
    if tag == f"{wanted}:latest":
        return "latest"
    return None


def find_model(models: list[dict], wanted: str) -> dict | None:
    exact = None
    latest = None
    for item in models:
        for tag in (item.get("name"), item.get("model")):
            kind = _local_tag(tag, wanted)
            if kind == "exact":
                exact = item
            elif kind == "latest" and latest is None:
                latest = item
    return exact or latest


def fetch_tags(client: httpx.Client, host: str) -> list[dict]:
    try:
        response = client.get(f"{host}/api/tags", timeout=5)
    except httpx.HTTPError as exc:
        raise RecordError(f"Could not list models at {host}: {exc}") from exc
    if response.status_code >= 400:
        raise RecordError(f"Ollama /api/tags returned HTTP {response.status_code}.")
    models = response.json().get("models")
    if not isinstance(models, list):
        raise RecordError("Ollama /api/tags did not return a model list.")
    return models


def pull_model(client: httpx.Client, host: str, name: str) -> None:
    print(f"Pulling {name}...", flush=True)
    try:
        with client.stream(
            "POST",
            f"{host}/api/pull",
            json={"name": name, "stream": True},
            timeout=None,
        ) as response:
            if response.status_code >= 400:
                raise RecordError(f"Pull of {name} returned HTTP {response.status_code}.")
            for line in response.iter_lines():
                if not line:
                    continue
                payload = json.loads(line)
                if payload.get("error"):
                    raise RecordError(f"Pull of {name} failed: {payload['error']}")
                status = payload.get("status")
                if status:
                    print(f"  {name}: {status}", flush=True)
    except httpx.HTTPError as exc:
        raise RecordError(f"Pull of {name} failed: {exc}") from exc


def ensure_models(client: httpx.Client, host: str, names: list[str]) -> dict[str, str]:
    models = fetch_tags(client, host)
    for name in names:
        if not model_installed(models, name):
            pull_model(client, host, name)
    models = fetch_tags(client, host)
    digests: dict[str, str] = {}
    for name in names:
        item = find_model(models, name)
        digest = "" if item is None else str(item.get("digest") or "")
        if not digest:
            raise RecordError(f"{name} is still missing from {host} after pull.")
        digests[name] = digest
    return digests


def wsl_hint(version_text: str, resolv_text: str) -> str:
    lowered = version_text.lower()
    if "microsoft" not in lowered and "wsl" not in lowered:
        return ""
    ip = ""
    for line in resolv_text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver" and parts[1] not in {"127.0.0.1", "::1"}:
            ip = parts[1]
            break
    if ip:
        return (
            "This shell looks like WSL2. If Ollama runs on Windows, set "
            f"OLLAMA_HOST=http://{ip}:11434. On Windows, set OLLAMA_HOST=0.0.0.0:11434 "
            "and restart Ollama so WSL can reach it. Try http://127.0.0.1:11434 first "
            "when localhost forwarding is on."
        )
    return (
        "This shell looks like WSL2. Try OLLAMA_HOST=http://127.0.0.1:11434. "
        "If Ollama is on Windows and localhost does not forward, use the nameserver "
        "in /etc/resolv.conf as the host."
    )


def local_wsl_hint() -> str:
    version = ""
    resolv = ""
    version_path = Path("/proc/version")
    resolv_path = Path("/etc/resolv.conf")
    if version_path.is_file():
        version = version_path.read_text(encoding="utf-8", errors="replace")
    if resolv_path.is_file():
        resolv = resolv_path.read_text(encoding="utf-8", errors="replace")
    return wsl_hint(version, resolv)


def hardware_note(explicit: str = "") -> str:
    if explicit.strip():
        return explicit.strip()
    parts: list[str] = []
    version_path = Path("/proc/version")
    if version_path.is_file():
        version = version_path.read_text(encoding="utf-8", errors="replace").lower()
        if "microsoft" in version:
            parts.append("WSL2")
    parts.append(platform.platform())
    try:
        output = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        output = ""
    parts.append(output.splitlines()[0] if output else "GPU not detected from nvidia-smi")
    return "; ".join(parts)


def recording_settings(host: str, chat_model: str, embed_model: str):
    base = load_settings()
    nodes = {name: ModelSpec(chat_model, "local") for name in NODE_NAMES}
    return replace(
        base,
        ollama_host=host.rstrip("/"),
        ollama_api_key="",
        nodes=nodes,
        embed=ModelSpec(embed_model, "local"),
    )


def decision_kind(example_id: str) -> str:
    return DECISION_KINDS.get(example_id, "approve")


def scripted_decision(kind: str, proposal: dict) -> dict:
    if kind == "reject":
        return {
            "action": "reject",
            "reason": "Recorded rejection. The proposal was not executed.",
        }
    if kind == "edit":
        return {"action": "edit", "payload": edited_payload(proposal)}
    return {"action": "approve"}


def edited_payload(proposal: dict) -> dict:
    from app.guardrails import validate_payload

    tool = proposal["tool"]
    updated = dict(proposal.get("payload") or {})
    if "amount_usd" in updated:
        current = float(updated["amount_usd"])
        updated["amount_usd"] = 25 if current != 25 else 40
    elif "grace_days" in updated:
        current = int(updated["grace_days"])
        updated["grace_days"] = 45 if current != 45 else 30
    elif "seats" in updated:
        current = int(updated["seats"])
        updated["seats"] = 8 if current != 8 else 6
    elif "include_versions" in updated:
        updated["include_versions"] = not bool(updated["include_versions"])
    elif isinstance(updated.get("reason"), str):
        updated["reason"] = f"{updated['reason']} Recorded edit."[:500]
    return validate_payload(tool, updated, reject_unknown=True)


def record_one(engine: Engine, capture: CaptureLLM, example: dict, *, embed_model: str) -> dict:
    kind = decision_kind(example["id"])
    held: dict = {}
    events: list[dict] = []

    def choose() -> dict:
        return scripted_decision(kind, held["proposal"])

    try:
        outcome = engine.run(
            request=example["request"],
            example_id="",
            demo=False,
            pace=0,
            emit=events.append,
            calls=[],
            thread_id=f"record-{example['id']}",
            on_pause=lambda proposal: held.update(proposal=proposal),
            decision_provider=choose,
        )
    except PayloadError as exc:
        raise RecordError(f"{example['id']} edit was rejected: {exc}") from exc
    if outcome.status == "error":
        raise RecordError(f"{example['id']} failed: {outcome.error}")
    if outcome.proposal is None:
        raise RecordError(f"{example['id']} finished without a proposal.")
    try:
        decision = scripted_decision(kind, outcome.proposal)
    except PayloadError as exc:
        raise RecordError(f"{example['id']} edit was rejected: {exc}") from exc
    return trace_from_capture(
        example,
        capture=capture,
        events=events,
        decision=decision,
        embed_model=embed_model,
    )


def trace_from_capture(
    example: dict,
    *,
    capture: CaptureLLM,
    events: list[dict],
    decision: dict,
    embed_model: str,
) -> dict:
    llm: dict[str, str] = {}
    models: dict[str, tuple[str, str]] = {}
    tokens: dict[str, tuple[int, int]] = {}
    for node in CHAT_NODES:
        result = capture.calls.get(node)
        if result is None:
            raise RecordError(f"{example['id']} did not call the local model for {node}.")
        cloud = result.provider == "cloud" or result.via == "ollama-cloud"
        if cloud or is_cloud_model(result.model):
            raise RecordError(f"{example['id']} {node} tried to call Ollama Cloud.")
        llm[node] = result.content
        models[node] = (result.model, "local")
        tokens[node] = (result.input_tokens, result.output_tokens)
    retrieval = _first_chunks(events)
    if not retrieval:
        raise RecordError(f"{example['id']} did not retrieve any chunks.")
    embed_usage = _retrieve_usage(events)
    if embed_usage.get("model") != embed_model or embed_usage.get("via") == "tfidf":
        raise RecordError(
            f"{example['id']} did not embed with local {embed_model}. "
            "Refusing to save a TF-IDF fallback as a real run."
        )
    delays = dict(DEFAULT_DELAYS_MS)
    for event in events:
        if event.get("type") == "node_end" and event.get("node") in delays:
            delays[event["node"]] = max(1, int(event.get("latency_ms") or 1))
    return {
        "id": example["id"],
        "title": example["title"],
        "blurb": example["blurb"],
        "request": example["request"],
        "hybrid": False,
        "origin": "recorded",
        "models": models,
        "tokens": tokens,
        "embed": {
            "model": embed_model,
            "provider": "local",
            "input_tokens": int(embed_usage.get("input_tokens") or 0),
        },
        "delays_ms": delays,
        "retrieval": retrieval,
        "llm": llm,
        "provenance": {"decision": decision},
    }


def _first_chunks(events: list[dict]) -> list[dict]:
    for event in events:
        if event.get("type") != "chunks":
            continue
        chunks = event.get("chunks") or []
        return [
            {"id": chunk["id"], "score": round(float(chunk["score"]), 4)}
            for chunk in chunks
            if isinstance(chunk, dict) and chunk.get("id")
        ]
    return []


def _retrieve_usage(events: list[dict]) -> dict:
    for event in events:
        if event.get("type") == "node_end" and event.get("node") == "retrieve":
            usage = event.get("usage") or {}
            return usage if isinstance(usage, dict) else {}
    return {}


def run_record(
    *,
    host: str,
    chat_model: str,
    embed_model: str,
    hardware: str,
    output: Path,
    client: httpx.Client | None = None,
) -> dict:
    assert_local_target(host, chat_model, embed_model)
    if not probe_ollama(host, timeout=3):
        hint = local_wsl_hint()
        message = f"Ollama is not reachable at {host}. Start it, or set OLLAMA_HOST."
        if hint:
            message = f"{message} {hint}"
        raise RecordError(message)
    owns_client = client is None
    http = client or httpx.Client(trust_env=False, timeout=180)
    try:
        digests = ensure_models(http, host, [chat_model, embed_model])
        settings = recording_settings(host, chat_model, embed_model)
        llm = OllamaLLM(settings, http)
        capture = CaptureLLM(llm)
        retriever = Retriever(load_docs(), settings, client=llm)
        engine = Engine(settings, capture, retriever, MemorySaver())
        recorded = []
        for example in scripted_catalog().values():
            if example.get("hybrid"):
                print(
                    f"Skipping {example['id']}: scripted hybrid, cloud is not called.",
                    flush=True,
                )
                continue
            print(f"Recording {example['id']} ({decision_kind(example['id'])})...", flush=True)
            capture.calls.clear()
            recorded.append(record_one(engine, capture, example, embed_model=embed_model))
            print(f"  captured {example['id']}", flush=True)
    finally:
        if owns_client:
            http.close()
    payload = dump_payload(
        recorded,
        recorded_at=datetime.now(UTC).date().isoformat(),
        hardware_note=hardware_note(hardware),
        model_digests=digests,
        chat_model=chat_model,
        embed_model=embed_model,
        ollama_host=host.rstrip("/"),
    )
    write_recorded(output, payload)
    print(f"Wrote {len(recorded)} traces to {output}", flush=True)
    print("Marked recorded from real local runs. The hybrid trace was left scripted.", flush=True)
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Record local Ollama runs into the demo replay file. Never calls Ollama Cloud.",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434"),
        help="Local Ollama base URL (env OLLAMA_HOST).",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("RECORD_MODEL", "qwen3:4b"),
        help="Local chat model for every node (env RECORD_MODEL).",
    )
    parser.add_argument(
        "--embed-model",
        default=os.environ.get("RECORD_EMBED_MODEL", "nomic-embed-text"),
        help="Local embedding model (env RECORD_EMBED_MODEL).",
    )
    parser.add_argument(
        "--hardware",
        default=os.environ.get("RECORD_HARDWARE", ""),
        help="Hardware note stored on the traces (env RECORD_HARDWARE).",
    )
    parser.add_argument(
        "--out",
        default=os.environ.get("RECORD_OUT", str(RECORDED_PATH)),
        help="Output JSON path (env RECORD_OUT).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        run_record(
            host=args.host.rstrip("/"),
            chat_model=args.model,
            embed_model=args.embed_model,
            hardware=args.hardware,
            output=Path(args.out),
        )
    except RecordError as exc:
        print(f"record: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
