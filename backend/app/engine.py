"""Run the graph until the approval interrupt, then resume it."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from langgraph.types import Command

from app.config import Settings
from app.cost import is_billed, is_cloud_model
from app.graph import build_graph
from app.llm import ModelError
from app.tools import ToolError
from app.traces import TRACES

logger = logging.getLogger("telafid")


@dataclass
class Outcome:
    status: str
    proposal: dict | None
    response: str | None
    tool_result: dict | None
    state: dict
    error: str | None = None


def preview_models(demo: bool, example_id: str, settings: Settings) -> tuple[dict, bool]:
    trace = TRACES.get(example_id) if demo and example_id else None
    models: dict[str, dict] = {}
    for node in ("classify", "grade", "reason", "propose"):
        if trace and node in trace["models"]:
            model, provider = trace["models"][node]
            via = "replay"
        else:
            spec = settings.nodes[node]
            model, provider = spec.model, spec.provider
            via = _via(demo, provider, model)
        models[node] = _card(model, provider, via)
    if demo:
        models["respond"] = {"model": "template", "provider": "local", "via": "template"}
    else:
        spec = settings.nodes["respond"]
        models["respond"] = _card(spec.model, spec.provider, _via(False, spec.provider, spec.model))
    if trace:
        embed = trace["embed"]
        models["retrieve"] = {"model": embed["model"], "provider": "local", "via": "replay"}
    else:
        models["retrieve"] = _card(
            settings.embed.model,
            settings.embed.provider,
            "replay" if demo else "local",
        )
    models["approval"] = {"model": "human", "provider": "local", "via": "checkpoint"}
    models["execute"] = {"model": "mock-ledger", "provider": "local", "via": "tool"}
    return models, bool(trace and trace["hybrid"])


def _card(model: str, provider: str, via: str) -> dict:
    billed = is_billed(model, provider)
    return {"model": model, "provider": "cloud" if billed else "local", "via": via}


def _via(demo: bool, provider: str, model: str) -> str:
    if demo:
        return "replay"
    if provider == "cloud":
        return "ollama-cloud"
    if is_cloud_model(model):
        return "local-daemon"
    return "local"


class Engine:
    def __init__(self, settings: Settings, llm, retriever, checkpointer) -> None:
        self.settings = settings
        self.llm = llm
        self.retriever = retriever
        self.graph = build_graph(checkpointer)

    def run(
        self,
        *,
        request: str,
        example_id: str,
        demo: bool,
        pace: float,
        emit,
        calls: list,
        thread_id: str,
        decision: dict | None = None,
        on_pause=None,
        decision_provider=None,
    ) -> Outcome:
        models, hybrid = preview_models(demo, example_id, self.settings)
        emit(
            {
                "type": "run_started",
                "request": request,
                "example_id": example_id,
                "mode": "demo" if demo else "live",
                "hybrid": hybrid,
                "models": models,
            }
        )
        try:
            self._preflight(demo)
            outcome = self._invoke(
                request=request,
                example_id=example_id,
                demo=demo,
                pace=0 if not demo else pace,
                emit=emit,
                calls=calls,
                thread_id=thread_id,
                decision=decision,
                on_pause=on_pause,
                decision_provider=decision_provider,
            )
        except Exception as exc:
            logger.exception("run failed")
            message = (
                str(exc)
                if isinstance(exc, (ModelError, ToolError, TimeoutError, ValueError))
                else "The run failed before it could finish."
            )
            emit({"type": "error", "message": message})
            emit({"type": "run_finished", "status": "error", "usage": []})
            return Outcome(
                status="error",
                proposal=None,
                response=None,
                tool_result=None,
                state={},
                error=message,
            )
        if outcome.status == "paused":
            return outcome
        label = "rejected" if outcome.status == "rejected" else "finished"
        emit(
            {
                "type": "run_finished",
                "status": label,
                "usage": (outcome.state or {}).get("usages") or [],
            }
        )
        return outcome

    def _preflight(self, demo: bool) -> None:
        if demo:
            return
        for name, spec in self.settings.nodes.items():
            if spec.provider == "cloud" and not self.settings.ollama_api_key:
                raise ModelError(
                    f"Node {name} is set to Ollama Cloud, but OLLAMA_API_KEY is empty. "
                    "Cloud is optional and billed per token."
                )
        embed = self.settings.embed
        if embed.provider == "cloud" or is_cloud_model(embed.model):
            raise ModelError(
                "Ollama Cloud has no embedding models. Keep embeddings on local nomic-embed-text."
            )

    def _invoke(
        self,
        *,
        request: str,
        example_id: str,
        demo: bool,
        pace: float,
        emit,
        calls: list,
        thread_id: str,
        decision: dict | None,
        on_pause,
        decision_provider,
    ) -> Outcome:
        config = {
            "configurable": {
                "thread_id": thread_id,
                "settings": self.settings,
                "llm": self.llm,
                "retriever": self.retriever,
                "emit": emit,
                "calls": calls,
                "pace": pace,
                "clock": {"t0": time.perf_counter(), "started": {}},
            }
        }
        result = self.graph.invoke(
            {
                "request": request,
                "example_id": example_id,
                "demo": demo,
                "usages": [],
                "chunks": [],
            },
            config,
        )
        if result.get("__interrupt__"):
            proposal = result.get("proposal")
            if on_pause is not None:
                on_pause(proposal)
            emit({"type": "approval_required", "proposal": proposal})
            if decision is not None:
                chosen = decision
            elif decision_provider is not None:
                chosen = decision_provider()
            else:
                return Outcome(
                    status="paused",
                    proposal=proposal,
                    response=None,
                    tool_result=None,
                    state=result,
                )
            if not isinstance(chosen, dict):
                chosen = {"action": "reject", "reason": "No decision was provided."}
            result = self.graph.invoke(Command(resume=chosen), config)
        action = (result.get("approval") or {}).get("action")
        status = "rejected" if action == "reject" else "finished"
        return Outcome(
            status=status,
            proposal=result.get("proposal"),
            response=result.get("response"),
            tool_result=result.get("tool_result"),
            state=result,
        )
