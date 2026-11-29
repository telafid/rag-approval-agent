"""Load and mark demo traces.

A recording file replaces the hand-written local examples. The hybrid example
stays scripted, because recording never calls Ollama Cloud.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.cost import is_cloud_model

RECORDED_PATH = Path(__file__).resolve().parent / "data" / "recorded_traces.json"
RECORDED_LABEL = "recorded from real local runs"
HYBRID_LABEL = "scripted hybrid — cloud is not called"
LOCAL_NODES = ("classify", "grade", "reason", "propose")


class TraceFileError(ValueError):
    pass


def annotate_scripted(traces: dict[str, dict]) -> dict[str, dict]:
    for trace in traces.values():
        hybrid = bool(trace.get("hybrid"))
        trace["origin"] = "scripted"
        trace["provenance"] = {
            "label": HYBRID_LABEL if hybrid else "scripted",
            "recorded_at": None,
            "hardware_note": "",
            "model_digests": {},
            "decision": None,
        }
    return traces


def read_recorded(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TraceFileError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise TraceFileError(f"{path} must be a JSON object.")
    return payload


def merge_recorded(catalog: dict[str, dict], payload: dict) -> dict[str, dict]:
    merged = {key: _copy_trace(value) for key, value in catalog.items()}
    entries = payload.get("traces")
    if not isinstance(entries, list):
        raise TraceFileError("Recorded file is missing a traces list.")
    for raw in entries:
        if not isinstance(raw, dict):
            raise TraceFileError("Each recorded trace must be an object.")
        if raw.get("hybrid") or raw.get("id") == "hybrid-export":
            continue
        trace = normalize_trace(raw, payload)
        if trace["id"] not in catalog or catalog[trace["id"]].get("hybrid"):
            raise TraceFileError(f"Unknown local example {trace['id']}.")
        merged[trace["id"]] = trace
    return merged


def normalize_trace(raw: dict, header: dict | None = None) -> dict:
    header = header or {}
    example_id = raw.get("id")
    if not isinstance(example_id, str) or not example_id:
        raise TraceFileError("A recorded trace needs an id.")
    if raw.get("hybrid") or example_id == "hybrid-export":
        raise TraceFileError("The hybrid trace stays scripted.")
    models = _pairs(raw.get("models"), example_id, "models")
    tokens = _pairs(raw.get("tokens"), example_id, "tokens")
    for node in LOCAL_NODES:
        if node not in models or node not in tokens:
            raise TraceFileError(f"{example_id} is missing {node}.")
        model, provider = models[node]
        if provider != "local" or is_cloud_model(model):
            raise TraceFileError(
                f"{example_id} {node} must be a local model. Recording does not call Ollama Cloud."
            )
    llm = raw.get("llm")
    if not isinstance(llm, dict) or any(not isinstance(llm.get(node), str) for node in LOCAL_NODES):
        raise TraceFileError(f"{example_id} is missing replay text for a model node.")
    retrieval = raw.get("retrieval")
    if not isinstance(retrieval, list) or not retrieval:
        raise TraceFileError(f"{example_id} is missing retrieved chunks.")
    embed = raw.get("embed")
    if not isinstance(embed, dict) or embed.get("provider") != "local":
        raise TraceFileError(f"{example_id} embeddings must stay on a local model.")
    if is_cloud_model(str(embed.get("model", ""))):
        raise TraceFileError(f"{example_id} embeddings cannot use a :cloud model.")
    provenance = raw.get("provenance") if isinstance(raw.get("provenance"), dict) else {}
    digests = provenance.get("model_digests")
    if not isinstance(digests, dict):
        header_digests = header.get("model_digests")
        digests = header_digests if isinstance(header_digests, dict) else {}
    decision = provenance.get("decision")
    return {
        "id": example_id,
        "title": str(raw.get("title") or example_id),
        "blurb": str(raw.get("blurb") or ""),
        "request": str(raw.get("request") or ""),
        "hybrid": False,
        "origin": "recorded",
        "models": models,
        "tokens": {node: (int(pair[0]), int(pair[1])) for node, pair in tokens.items()},
        "embed": {
            "model": str(embed["model"]),
            "provider": "local",
            "input_tokens": int(embed.get("input_tokens") or 0),
        },
        "delays_ms": {
            str(key): int(value) for key, value in (raw.get("delays_ms") or {}).items()
        },
        "retrieval": _retrieval(example_id, retrieval),
        "llm": {node: llm[node] for node in LOCAL_NODES},
        "provenance": {
            "label": RECORDED_LABEL,
            "recorded_at": provenance.get("recorded_at") or header.get("recorded_at"),
            "hardware_note": str(
                provenance.get("hardware_note") or header.get("hardware_note") or ""
            ),
            "model_digests": {str(key): str(value) for key, value in digests.items()},
            "decision": decision if isinstance(decision, dict) else None,
        },
    }


def dump_payload(
    traces: list[dict],
    *,
    recorded_at: str,
    hardware_note: str,
    model_digests: dict[str, str],
    chat_model: str,
    embed_model: str,
    ollama_host: str,
) -> dict:
    header = {
        "label": RECORDED_LABEL,
        "recorded_at": recorded_at,
        "hardware_note": hardware_note,
        "model_digests": model_digests,
        "chat_model": chat_model,
        "embed_model": embed_model,
        "ollama_host": ollama_host,
    }
    return {**header, "traces": [_serialize(trace) for trace in traces]}


def write_recorded(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _serialize(trace: dict) -> dict:
    body = _copy_trace(trace)
    body["models"] = {
        node: [model, provider] for node, (model, provider) in trace["models"].items()
    }
    body["tokens"] = {node: [left, right] for node, (left, right) in trace["tokens"].items()}
    return body


def _copy_trace(trace: dict) -> dict:
    body = json.loads(json.dumps(_jsonable(trace)))
    if isinstance(body.get("models"), dict):
        body["models"] = {key: tuple(value) for key, value in body["models"].items()}
    if isinstance(body.get("tokens"), dict):
        body["tokens"] = {key: tuple(value) for key, value in body["tokens"].items()}
    return body


def _jsonable(value):
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value


def _retrieval(example_id: str, retrieval: list) -> list[dict]:
    cleaned = []
    for item in retrieval:
        if isinstance(item, dict) and item.get("id") is not None and item.get("score") is not None:
            cleaned.append({"id": str(item["id"]), "score": float(item["score"])})
    if not cleaned:
        raise TraceFileError(f"{example_id} is missing retrieved chunks.")
    return cleaned


def _pairs(raw: object, example_id: str, label: str) -> dict[str, tuple]:
    if not isinstance(raw, dict):
        raise TraceFileError(f"{example_id} is missing {label}.")
    pairs: dict[str, tuple] = {}
    for node, spec in raw.items():
        if not isinstance(spec, (list, tuple)) or len(spec) != 2:
            raise TraceFileError(f"{example_id} {label}.{node} must be a pair.")
        pairs[str(node)] = (spec[0], spec[1])
    return pairs
