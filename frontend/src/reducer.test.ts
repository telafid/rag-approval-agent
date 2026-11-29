import { describe, expect, it } from "vitest";

import { formatCost, totalCost } from "./format";
import { applyEvents, initialState, reduce } from "./reducer";
import type { ServerEvent, Usage } from "./types";

const localUsage: Usage = {
  node: "classify",
  model: "qwen3:4b",
  provider: "local",
  via: "replay",
  input_tokens: 100,
  output_tokens: 20,
  cost_usd: 0,
};

const cloudUsage: Usage = {
  node: "reason",
  model: "gpt-oss:20b",
  provider: "cloud",
  via: "replay",
  input_tokens: 1800,
  output_tokens: 320,
  cost_usd: 0.000308,
};

describe("run reducer", () => {
  it("lights nodes in order and pauses at approval before execute", () => {
    const events: ServerEvent[] = [
      { seq: 1, type: "run_started", mode: "demo", request: "credit", models: {} },
      { seq: 2, type: "node_start", node: "classify", ts: 0 },
      { seq: 3, type: "node_start", node: "classify", ts: 5 },
      {
        seq: 4,
        type: "node_end",
        node: "classify",
        ts: 40,
        latency_ms: 40,
        usage: localUsage,
        output: { intent: "sla_credit", workspace_id: "ACME-123" },
      },
      { seq: 5, type: "node_start", node: "approval", ts: 80 },
      { seq: 6, type: "approval_required", proposal: proposal() },
    ];
    const state = applyEvents(initialState(), events);
    expect(state.status).toBe("awaiting_approval");
    expect(state.nodes.classify.status).toBe("done");
    expect(state.nodes.approval.status).toBe("waiting");
    expect(state.nodes.execute.status).toBe("idle");
    expect(state.usages).toHaveLength(1);
    expect(state.usages[0].cost_usd).toBe(0);
    expect(state.proposal?.tool).toBe("issue_sla_credit");
  });

  it("marks execute skipped on reject and keeps cloud cost only on billed rows", () => {
    let state = reduce(initialState(), {
      seq: 1,
      type: "node_end",
      node: "reason",
      ts: 100,
      latency_ms: 100,
      usage: cloudUsage,
    });
    state = reduce(state, { seq: 2, type: "node_skip", node: "execute", ts: 120 });
    state = reduce(state, { seq: 3, type: "run_finished", status: "rejected" });
    state = reduce(state, { seq: 3, type: "run_finished", status: "finished" });
    expect(state.nodes.execute.status).toBe("skipped");
    expect(state.status).toBe("rejected");
    expect(totalCost(state.usages)).toBeCloseTo(0.000308);
    expect(formatCost(0, "local")).toBe("$0.00");
    expect(formatCost(0.000308, "cloud")).toBe("$0.000308");
  });
});

function proposal() {
  return {
    tool: "issue_sla_credit",
    payload: { workspace_id: "ACME-123", amount_usd: 40, period: "2026-03", reason: "March band." },
    citations: ["sla-credits"],
    rationale: "Ten percent of 400 is 40.",
    grounded: true,
    requires_approval: true,
    side_effect: true,
    rewritten: false,
  };
}
