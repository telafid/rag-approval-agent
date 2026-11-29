"""In-memory runs. One process, no auth — keep it on localhost."""

from __future__ import annotations

import asyncio
import threading
import uuid

from langgraph.checkpoint.memory import MemorySaver

from app.config import Settings
from app.engine import Engine
from app.guardrails import PayloadError, validate_payload
from app.traces import TRACES


class Session:
    def __init__(self, request: str, example_id: str, mode: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.request = request
        self.example_id = example_id
        self.mode = mode
        self.status = "running"
        self.events: list[dict] = []
        self.queues: list[asyncio.Queue] = []
        self.lock = threading.Lock()
        self.loop = asyncio.get_running_loop()
        self.resume_event = threading.Event()
        self.decision: dict | None = None
        self.proposal: dict | None = None
        self.calls: list = []
        self.error: str | None = None
        self.response: str | None = None
        self.tool_result: dict | None = None

    def emit(self, event: dict) -> None:
        payload = dict(event)
        with self.lock:
            payload["seq"] = len(self.events) + 1
            self.events.append(payload)
            queues = list(self.queues)
        for queue in queues:
            self.loop.call_soon_threadsafe(queue.put_nowait, payload)

    def subscribe(self) -> tuple[list[dict], asyncio.Queue]:
        queue: asyncio.Queue = asyncio.Queue()
        with self.lock:
            backlog = list(self.events)
            self.queues.append(queue)
        return backlog, queue

    def snapshot(self) -> dict:
        return {
            "run_id": self.id,
            "status": self.status,
            "mode": self.mode,
            "request": self.request,
            "example_id": self.example_id,
            "tool_called": bool(self.calls),
            "calls": self.calls,
            "error": self.error,
            "response": self.response,
            "tool_result": self.tool_result,
            "proposal": self.proposal,
        }


class RunManager:
    def __init__(self, settings: Settings, llm, retriever, mode: str) -> None:
        self.settings = settings
        self.mode = mode
        self.engine = Engine(settings, llm, retriever, MemorySaver())
        self.sessions: dict[str, Session] = {}

    def start(self, request: str, example_id: str) -> Session:
        example_id = example_id or ""
        if example_id in TRACES and request.strip() != TRACES[example_id]["request"]:
            example_id = ""
        session = Session(request.strip(), example_id, self.mode)
        self.sessions[session.id] = session
        thread = threading.Thread(
            target=self._run,
            args=(session,),
            name=f"run-{session.id}",
            daemon=True,
        )
        thread.start()
        return session

    def _run(self, session: Session) -> None:
        def on_pause(proposal: dict) -> None:
            session.proposal = proposal
            session.status = "awaiting_approval"

        def decision_provider() -> dict:
            if not session.resume_event.wait(self.settings.approval_timeout_s):
                raise TimeoutError("Approval timed out before a decision arrived.")
            return session.decision or {"action": "reject", "reason": "No decision was provided."}

        outcome = self.engine.run(
            request=session.request,
            example_id=session.example_id,
            demo=session.mode == "demo",
            pace=self.settings.demo_pace,
            emit=session.emit,
            calls=session.calls,
            thread_id=session.id,
            on_pause=on_pause,
            decision_provider=decision_provider,
        )
        session.response = outcome.response
        session.tool_result = outcome.tool_result
        session.error = outcome.error
        if outcome.status == "error":
            session.status = "error"
        elif outcome.status == "rejected":
            session.status = "rejected"
        elif outcome.status == "paused":
            session.status = "awaiting_approval"
        else:
            session.status = "finished"

    def get(self, run_id: str) -> Session | None:
        return self.sessions.get(run_id)

    def decide(
        self,
        session: Session,
        action: str,
        payload: dict | None,
        reason: str | None,
    ) -> None:
        if session.status != "awaiting_approval" or session.resume_event.is_set():
            raise DecisionError("This run is not waiting for approval.", 409)
        if session.proposal is None:
            raise DecisionError("This run has no proposal to approve.", 409)
        if action == "reject":
            text = (reason or "").strip()
            if len(text) < 3:
                raise DecisionError("A rejection needs a short reason.", 422)
            decision = {"action": "reject", "reason": text}
        elif action == "edit":
            try:
                normalized = validate_payload(
                    session.proposal["tool"],
                    payload or {},
                    reject_unknown=True,
                )
            except PayloadError as exc:
                raise DecisionError(str(exc), 422) from exc
            decision = {"action": "edit", "payload": normalized}
        elif action == "approve":
            decision = {"action": "approve"}
        else:
            raise DecisionError("Action must be approve, edit, or reject.", 422)
        session.decision = decision
        session.status = "running"
        session.emit(
            {
                "type": "approval_received",
                "action": action,
                "reason": decision.get("reason"),
            }
        )
        session.resume_event.set()


class DecisionError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code
