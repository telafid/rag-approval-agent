export const PIPELINE = [
  { id: "classify", label: "Classify", hint: "Intent" },
  { id: "retrieve", label: "Retrieve", hint: "Chunks" },
  { id: "grade", label: "Grade", hint: "Keep or drop" },
  { id: "reason", label: "Reason", hint: "Grounded" },
  { id: "propose", label: "Propose", hint: "Tool call" },
  { id: "approval", label: "Approval", hint: "Checkpoint" },
  { id: "execute", label: "Execute", hint: "Mock ledger" },
  { id: "respond", label: "Respond", hint: "Operator note" },
] as const;

export type NodeId = (typeof PIPELINE)[number]["id"];

export type NodeStatus = "idle" | "active" | "waiting" | "done" | "skipped" | "error";

export interface Usage {
  node: string;
  model: string;
  provider: string;
  via: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface Chunk {
  id: string;
  title: string;
  source: string;
  text: string;
  score: number;
  used: boolean;
}

export interface Proposal {
  tool: string;
  payload: Record<string, string | number | boolean>;
  citations: string[];
  rationale: string;
  grounded: boolean;
  requires_approval: boolean;
  side_effect: boolean;
  rewritten: boolean;
}

export interface Step {
  seq: number;
  node: string;
  start: number;
  latency: number;
  output?: Record<string, unknown> | null;
  skipped?: boolean;
}

export interface ModelCard {
  model: string;
  provider: string;
  via: string;
}

export interface RunState {
  runId: string | null;
  mode: "demo" | "live" | null;
  hybrid: boolean;
  status: "idle" | "running" | "awaiting_approval" | "finished" | "rejected" | "error";
  request: string;
  nodes: Record<NodeId, { status: NodeStatus; latencyMs?: number; startedAt?: number }>;
  chunks: Chunk[];
  steps: Step[];
  proposal: Proposal | null;
  approval: { action: string; reason?: string | null } | null;
  response: string | null;
  usages: Usage[];
  models: Record<string, ModelCard>;
  error: string | null;
  warning: string | null;
  seenSeq: number;
}

export interface ServerEvent {
  seq?: number;
  type: string;
  ts?: number;
  node?: NodeId;
  latency_ms?: number;
  output?: Record<string, unknown> | null;
  usage?: Usage | null;
  chunks?: Chunk[];
  proposal?: Proposal;
  text?: string;
  message?: string;
  status?: string;
  mode?: "demo" | "live";
  hybrid?: boolean;
  models?: Record<string, ModelCard>;
  request?: string;
  action?: string;
  reason?: string | null;
  runId?: string | null;
}

export interface Example {
  id: string;
  title: string;
  blurb: string;
  request: string;
  hybrid: boolean;
  origin?: "recorded" | "scripted";
  provenance_label?: string;
}

export interface PublicConfig {
  mode: "demo" | "live";
  ollama_reachable: boolean;
  ollama_host: string;
  ollama_cloud_host: string;
  cloud_key_set: boolean;
  cloud_is_billed: boolean;
  cloud_has_free_tier: boolean;
  price_input_per_mtok: number;
  price_output_per_mtok: number;
  price_note: string;
  nodes: Record<string, { model: string; provider: string }>;
  embed: { model: string; provider: string };
  local_slms: string[];
  cloud_models: string[];
  scenario_date: string;
}
