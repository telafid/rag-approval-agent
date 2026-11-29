"""LangGraph pipeline with an approval interrupt before any tool runs."""

from __future__ import annotations

import time
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.config import ModelSpec, Settings
from app.cost import usage_record
from app.guardrails import PayloadError, apply_guardrails, validate_payload
from app.llm import ModelError
from app.parsing import parse_json
from app.policy import INTENTS, classify_request
from app.prompts import (
    CLASSIFY_SYSTEM,
    GRADE_SYSTEM,
    PROPOSE_SYSTEM,
    REASON_SYSTEM,
    RESPOND_SYSTEM,
    classify_user,
    grade_user,
    propose_user,
    reason_user,
    respond_user,
)
from app.tools import ToolError, perform, render_completion, render_rejection
from app.traces import DEFAULT_DELAYS_MS, TRACES

JSON_NODES = {"classify", "grade", "propose"}


class State(TypedDict, total=False):
    request: str
    example_id: str
    demo: bool
    intent: str
    workspace_id: str | None
    summary: str
    chunks: list[dict]
    reasoning: str
    proposal: dict
    approval: dict
    tool_result: dict
    response: str
    usages: list[dict]


def model_for(state: State, settings: Settings, node: str) -> ModelSpec:
    example = state.get("example_id") if state.get("demo") else ""
    trace = TRACES.get(example or "")
    if trace and node in trace["models"]:
        model, provider = trace["models"][node]
        return ModelSpec(model, provider)
    return settings.nodes[node]


def _emit(config: RunnableConfig, event: dict) -> None:
    clock = config["configurable"]["clock"]
    payload = dict(event)
    payload.setdefault("ts", int((time.perf_counter() - clock["t0"]) * 1000))
    config["configurable"]["emit"](payload)


def _mark_start(config: RunnableConfig, name: str) -> None:
    clock = config["configurable"]["clock"]
    if name in clock["started"]:
        return
    clock["started"][name] = time.perf_counter()
    _emit(config, {"type": "node_start", "node": name})


def _latency(config: RunnableConfig, name: str) -> int:
    clock = config["configurable"]["clock"]
    return int((time.perf_counter() - clock["started"][name]) * 1000)


def _pace(config: RunnableConfig, state: State, name: str) -> None:
    pace = config["configurable"].get("pace") or 0
    if pace <= 0 or not state.get("demo") or name == "approval":
        return
    example = state.get("example_id") or ""
    delays = TRACES[example]["delays_ms"] if example in TRACES else DEFAULT_DELAYS_MS
    milliseconds = delays.get(name, 0)
    if milliseconds:
        time.sleep(milliseconds / 1000 * pace)


def _usages(state: State, usage: dict | None) -> list[dict]:
    items = list(state.get("usages") or [])
    if usage:
        items.append(usage)
    return items


def _call(state: State, config: RunnableConfig, node: str, system: str, user: str):
    settings: Settings = config["configurable"]["settings"]
    spec = model_for(state, settings, node)
    result = config["configurable"]["llm"].complete(
        node=node,
        system=system,
        user=user,
        model=spec.model,
        provider=spec.provider,
        example_id=state.get("example_id") if state.get("demo") else "",
        json_mode=node in JSON_NODES,
    )
    usage = usage_record(
        node=node,
        model=result.model,
        provider=result.provider,
        via=result.via,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        price_input_per_mtok=settings.price_input_per_mtok,
        price_output_per_mtok=settings.price_output_per_mtok,
    )
    return result, usage


def _wrap(name: str, fn):
    def node(state: State, config: RunnableConfig) -> dict:
        _mark_start(config, name)
        _pace(config, state, name)
        update = fn(state, config)
        output = update.pop("step_output", None)
        usage = update.pop("step_usage", None)
        _emit(
            config,
            {
                "type": "node_end",
                "node": name,
                "latency_ms": _latency(config, name),
                "output": output,
                "usage": usage,
            },
        )
        return update

    node.__name__ = name
    return node


def _classify(state: State, config: RunnableConfig) -> dict:
    result, usage = _call(
        state,
        config,
        "classify",
        CLASSIFY_SYSTEM,
        classify_user(state["request"]),
    )
    try:
        data = parse_json(result.content)
    except (ValueError, TypeError):
        intent, workspace = classify_request(state["request"])
        data = {
            "intent": intent,
            "workspace_id": workspace,
            "summary": "Keyword fallback.",
            "fallback": True,
        }
    intent = data.get("intent") if data.get("intent") in INTENTS else "other"
    workspace = data.get("workspace_id")
    if not isinstance(workspace, str):
        workspace = None
    return {
        "intent": intent,
        "workspace_id": workspace,
        "summary": str(data.get("summary") or ""),
        "usages": _usages(state, usage),
        "step_output": {"intent": intent, "workspace_id": workspace},
        "step_usage": usage,
    }


def _retrieve(state: State, config: RunnableConfig) -> dict:
    chunks, meta = config["configurable"]["retriever"].search(
        state["request"],
        state.get("example_id") or "",
        bool(state.get("demo")),
    )
    settings: Settings = config["configurable"]["settings"]
    usage = usage_record(
        node="retrieve",
        model=meta["model"],
        provider=meta["provider"],
        via=meta["via"],
        input_tokens=meta["input_tokens"],
        output_tokens=meta["output_tokens"],
        price_input_per_mtok=settings.price_input_per_mtok,
        price_output_per_mtok=settings.price_output_per_mtok,
    )
    if meta.get("fallback"):
        _emit(
            config,
            {
                "type": "warning",
                "message": (
                    "Ollama embeddings were unreachable. Chunks were ranked with the "
                    "offline TF-IDF index instead."
                ),
            },
        )
    _emit(config, {"type": "chunks", "chunks": chunks})
    return {
        "chunks": chunks,
        "usages": _usages(state, usage),
        "step_output": {"count": len(chunks)},
        "step_usage": usage,
    }


def _grade(state: State, config: RunnableConfig) -> dict:
    chunks = list(state.get("chunks") or [])
    result, usage = _call(
        state,
        config,
        "grade",
        GRADE_SYSTEM,
        grade_user(state["request"], chunks),
    )
    try:
        data = parse_json(result.content)
        grades = {
            item["id"]: bool(item.get("relevant"))
            for item in data.get("grades") or []
            if isinstance(item, dict) and item.get("id")
        }
    except (ValueError, TypeError):
        grades = {chunk["id"]: index < 3 for index, chunk in enumerate(chunks)}
    graded = [{**chunk, "used": bool(grades.get(chunk["id"], False))} for chunk in chunks]
    _emit(config, {"type": "chunks", "chunks": graded})
    kept = [chunk["id"] for chunk in graded if chunk["used"]]
    dropped = [chunk["id"] for chunk in graded if not chunk["used"]]
    return {
        "chunks": graded,
        "usages": _usages(state, usage),
        "step_output": {"kept": kept, "dropped": dropped},
        "step_usage": usage,
    }


def _reason(state: State, config: RunnableConfig) -> dict:
    result, usage = _call(
        state,
        config,
        "reason",
        REASON_SYSTEM,
        reason_user(state["request"], state.get("intent") or "other", state.get("chunks") or []),
    )
    text = result.content.strip()
    try:
        data = parse_json(text)
        if isinstance(data.get("analysis"), str):
            text = data["analysis"].strip()
    except (ValueError, TypeError):
        pass
    return {
        "reasoning": text,
        "usages": _usages(state, usage),
        "step_output": {"excerpt": text[:180]},
        "step_usage": usage,
    }


def _propose(state: State, config: RunnableConfig) -> dict:
    result, usage = _call(
        state,
        config,
        "propose",
        PROPOSE_SYSTEM,
        propose_user(
            state["request"],
            state.get("intent") or "other",
            state.get("reasoning") or "",
            state.get("chunks") or [],
        ),
    )
    try:
        raw = parse_json(result.content)
    except (ValueError, TypeError):
        raw = {
            "tool": "decline_request",
            "payload": {
                "workspace_id": state.get("workspace_id") or "NONE",
                "reason": "The model did not return a valid proposal.",
            },
            "citations": [
                chunk["id"] for chunk in state.get("chunks") or [] if chunk.get("used")
            ][:3],
            "rationale": "Falling back to a refusal because the proposal was not valid JSON.",
        }
    proposal = apply_guardrails(raw, state.get("chunks") or [])
    _emit(config, {"type": "proposal", "proposal": proposal})
    return {
        "proposal": proposal,
        "usages": _usages(state, usage),
        "step_output": {"tool": proposal["tool"], "rewritten": proposal["rewritten"]},
        "step_usage": usage,
    }


def _approval(state: State, config: RunnableConfig) -> dict:
    del config
    decision = interrupt(state["proposal"])
    allowed = {"approve", "edit", "reject"}
    if not isinstance(decision, dict) or decision.get("action") not in allowed:
        decision = {"action": "reject", "reason": "Unusable approval decision."}
    stored = {"action": decision["action"]}
    if decision["action"] == "reject":
        stored["reason"] = str(decision.get("reason") or "")
    if decision["action"] == "edit":
        stored["payload"] = decision.get("payload") or {}
    return {"approval": stored, "step_output": {"action": decision["action"]}}


def _execute(state: State, config: RunnableConfig) -> dict:
    approval = state.get("approval") or {}
    action = approval.get("action")
    if action not in {"approve", "edit"}:
        raise ToolError("Refusing to execute without an approval.")
    proposal = state["proposal"]
    payload = approval["payload"] if action == "edit" else proposal["payload"]
    try:
        validated = validate_payload(proposal["tool"], payload, reject_unknown=False)
    except PayloadError as exc:
        raise ToolError(str(exc)) from exc
    result = perform(proposal["tool"], validated, config["configurable"]["calls"])
    return {
        "tool_result": result,
        "step_output": {
            "tool": result["tool"],
            "reference": result["reference"],
            "status": result["status"],
            "message": result["message"],
            "payload": result["payload"],
            "side_effect": result["side_effect"],
        },
    }


def _respond(state: State, config: RunnableConfig) -> dict:
    approval = state.get("approval") or {}
    if approval.get("action") == "reject":
        _emit(config, {"type": "node_skip", "node": "execute"})
        text = render_rejection(state)
        _emit(config, {"type": "response", "text": text})
        return {"response": text, "step_output": {"status": "rejected"}}
    text = render_completion(state)
    usage = None
    if not state.get("demo"):
        try:
            result, usage = _call(
                state,
                config,
                "respond",
                RESPOND_SYSTEM,
                respond_user(
                    state["tool_result"]["reference"],
                    state["tool_result"]["message"],
                    (state.get("proposal") or {}).get("rationale") or "",
                ),
            )
            if state["tool_result"]["reference"] in result.content:
                text = result.content.strip()
            # A reply that drops the ledger reference is not shown, but the
            # call already happened. Keep its usage so a billed respond is metered.
        except ModelError:
            usage = None
            text = render_completion(state)
    _emit(config, {"type": "response", "text": text})
    update: dict = {"response": text, "step_output": {"status": "completed"}}
    if usage:
        update["usages"] = _usages(state, usage)
        update["step_usage"] = usage
    return update


def _route(state: State) -> str:
    action = (state.get("approval") or {}).get("action")
    if action == "reject":
        return "respond"
    return "execute"


def build_graph(checkpointer):
    graph = StateGraph(State)
    graph.add_node("classify", _wrap("classify", _classify))
    graph.add_node("retrieve", _wrap("retrieve", _retrieve))
    graph.add_node("grade", _wrap("grade", _grade))
    graph.add_node("reason", _wrap("reason", _reason))
    graph.add_node("propose", _wrap("propose", _propose))
    graph.add_node("approval", _wrap("approval", _approval))
    graph.add_node("execute", _wrap("execute", _execute))
    graph.add_node("respond", _wrap("respond", _respond))
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "retrieve")
    graph.add_edge("retrieve", "grade")
    graph.add_edge("grade", "reason")
    graph.add_edge("reason", "propose")
    graph.add_edge("propose", "approval")
    graph.add_conditional_edges(
        "approval",
        _route,
        {"execute": "execute", "respond": "respond"},
    )
    graph.add_edge("execute", "respond")
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=checkpointer)
