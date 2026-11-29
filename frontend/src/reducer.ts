import { PIPELINE, type NodeId, type RunState, type ServerEvent, type Usage } from "./types";

function idleNodes(): RunState["nodes"] {
  return Object.fromEntries(
    PIPELINE.map((node) => [node.id, { status: "idle" as const }]),
  ) as RunState["nodes"];
}

export function initialState(): RunState {
  return {
    runId: null,
    mode: null,
    hybrid: false,
    status: "idle",
    request: "",
    nodes: idleNodes(),
    chunks: [],
    steps: [],
    proposal: null,
    approval: null,
    response: null,
    usages: [],
    models: {},
    error: null,
    warning: null,
    seenSeq: 0,
  };
}

export function reduce(state: RunState, event: ServerEvent): RunState {
  if (event.seq && event.seq <= state.seenSeq) return state;
  const seenSeq = event.seq ?? state.seenSeq;
  switch (event.type) {
    case "local_reset":
      return {
        ...initialState(),
        runId: event.runId ?? null,
        request: event.request ?? "",
        status: "running",
        seenSeq,
      };
    case "run_started":
      return {
        ...initialState(),
        runId: state.runId,
        seenSeq,
        mode: event.mode ?? null,
        hybrid: Boolean(event.hybrid),
        status: "running",
        request: event.request ?? state.request,
        models: event.models ?? {},
      };
    case "node_start": {
      if (!event.node) return { ...state, seenSeq };
      const current = state.nodes[event.node].status;
      if (current === "active" || current === "waiting" || current === "done") {
        return { ...state, seenSeq };
      }
      return {
        ...state,
        seenSeq,
        status: state.status === "awaiting_approval" ? "running" : state.status,
        nodes: {
          ...state.nodes,
          [event.node]: { status: "active", startedAt: event.ts ?? 0 },
        },
      };
    }
    case "node_end": {
      if (!event.node) return { ...state, seenSeq };
      const usage = isUsage(event.usage) ? event.usage : null;
      const start = Math.max(0, (event.ts ?? 0) - (event.latency_ms ?? 0));
      return {
        ...state,
        seenSeq,
        nodes: {
          ...state.nodes,
          [event.node]: { status: "done", latencyMs: event.latency_ms ?? 0, startedAt: start },
        },
        steps: [
          ...state.steps,
          {
            seq: event.seq ?? state.steps.length + 1,
            node: event.node,
            start,
            latency: event.latency_ms ?? 0,
            output: event.output,
          },
        ],
        usages: usage ? [...state.usages, usage] : state.usages,
      };
    }
    case "node_skip": {
      if (!event.node) return { ...state, seenSeq };
      return {
        ...state,
        seenSeq,
        nodes: {
          ...state.nodes,
          [event.node]: { status: "skipped", latencyMs: 0, startedAt: event.ts ?? 0 },
        },
        steps: [
          ...state.steps,
          {
            seq: event.seq ?? state.steps.length + 1,
            node: event.node,
            start: event.ts ?? 0,
            latency: 0,
            skipped: true,
          },
        ],
      };
    }
    case "chunks":
      return { ...state, seenSeq, chunks: event.chunks ?? [] };
    case "proposal":
      return { ...state, seenSeq, proposal: event.proposal ?? state.proposal };
    case "approval_required":
      return {
        ...state,
        seenSeq,
        proposal: event.proposal ?? state.proposal,
        status: "awaiting_approval",
        nodes: {
          ...state.nodes,
          approval: { ...state.nodes.approval, status: "waiting" },
        },
      };
    case "approval_received":
      return {
        ...state,
        seenSeq,
        status: "running",
        approval: { action: event.action ?? "", reason: event.reason },
      };
    case "response":
      return { ...state, seenSeq, response: event.text ?? "" };
    case "warning":
      return { ...state, seenSeq, warning: event.message ?? state.warning };
    case "error":
      return {
        ...state,
        seenSeq,
        status: "error",
        error: event.message ?? "The run failed.",
      };
    case "run_finished":
      return {
        ...state,
        seenSeq,
        status:
          event.status === "rejected"
            ? "rejected"
            : event.status === "error"
              ? "error"
              : "finished",
      };
    default:
      return { ...state, seenSeq };
  }
}

export function applyEvents(state: RunState, events: ServerEvent[]): RunState {
  return events.reduce(reduce, state);
}

function isUsage(value: unknown): value is Usage {
  return Boolean(value && typeof value === "object" && "model" in value);
}

export function isNodeId(value: string): value is NodeId {
  return PIPELINE.some((node) => node.id === value);
}
