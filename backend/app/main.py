"""FastAPI surface: start a run, stream it, resume it at the checkpoint."""

from __future__ import annotations

import json
import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.config import load_settings, public_config
from app.corpus import load_docs
from app.llm import OllamaLLM, ScriptedLLM, probe_ollama
from app.rag import Retriever
from app.service import DecisionError, RunManager
from app.traces import list_examples

logger = logging.getLogger("telafid")


class RunIn(BaseModel):
    request: str = Field(min_length=3, max_length=4000)
    example_id: str | None = None


class DecisionIn(BaseModel):
    action: str
    payload: dict | None = None
    reason: str | None = None


def forced_demo(demo_mode: str) -> bool:
    return demo_mode in {"1", "true", "yes", "on"}


def decide_mode(demo_mode: str, reachable: bool) -> str:
    if forced_demo(demo_mode):
        return "demo"
    if demo_mode in {"0", "false", "no", "off"}:
        return "live"
    return "live" if reachable else "demo"


def create_app() -> FastAPI:
    settings = load_settings()
    # A forced replay must not touch Ollama, including a host set to ollama.com.
    # Auto and live still probe so a missing daemon can fall back to the traces.
    if forced_demo(settings.demo_mode):
        reachable = False
    else:
        reachable = probe_ollama(settings.ollama_host)
    mode = decide_mode(settings.demo_mode, reachable)
    docs = load_docs()
    if mode == "live":
        llm = OllamaLLM(settings)
        retriever = Retriever(docs, settings, client=llm)
    else:
        llm = ScriptedLLM()
        retriever = Retriever(docs, settings, client=None, force_tfidf=True)
    manager = RunManager(settings, llm, retriever, mode)

    app = FastAPI(title="Telafid approval-gated RAG", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.manager = manager
    app.state.settings = settings
    app.state.ollama_reachable = reachable

    @app.get("/api/health")
    def health() -> dict:
        return {
            "ok": True,
            "mode": manager.mode,
            "ollama_reachable": reachable,
            "service": "telafid-rag",
        }

    @app.get("/api/config")
    def config() -> dict:
        return public_config(settings, manager.mode, reachable)

    @app.get("/api/examples")
    def examples() -> dict:
        return {"examples": list_examples()}

    @app.post("/api/runs")
    async def start_run(body: RunIn) -> dict:
        session = manager.start(body.request, body.example_id or "")
        return {"run_id": session.id, "mode": session.mode}

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        session = _session(manager, run_id)
        return session.snapshot()

    @app.post("/api/runs/{run_id}/decision")
    def decide(run_id: str, body: DecisionIn) -> dict:
        session = _session(manager, run_id)
        try:
            manager.decide(session, body.action, body.payload, body.reason)
        except DecisionError as exc:
            raise HTTPException(exc.status_code, str(exc)) from exc
        return {"ok": True, "status": session.status}

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str) -> StreamingResponse:
        session = _session(manager, run_id)

        async def generate():
            backlog, queue = session.subscribe()
            for event in backlog:
                yield _sse(event)
                if event["type"] in {"run_finished", "error"} and event["type"] == "run_finished":
                    return
            while True:
                event = await queue.get()
                yield _sse(event)
                if event["type"] == "run_finished":
                    return

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/")
    def root() -> dict:
        return {
            "service": "telafid-rag",
            "health": "/api/health",
            "events": "/api/runs/{id}/events",
        }

    return app


def _session(manager: RunManager, run_id: str):
    session = manager.get(run_id)
    if session is None:
        raise HTTPException(404, "Unknown run.")
    return session


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


app = create_app()


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()
