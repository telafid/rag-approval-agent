import type { Usage } from "./types";

export function formatCost(value: number, provider: string): string {
  if (provider !== "cloud" || value <= 0) return "$0.00";
  return `$${value.toFixed(6)}`;
}

export function formatTokens(value: number): string {
  return value.toLocaleString("en-US");
}

export function totalTokens(usages: Usage[]): number {
  return usages.reduce((sum, item) => sum + item.input_tokens + item.output_tokens, 0);
}

export function totalCost(usages: Usage[]): number {
  return usages.reduce((sum, item) => sum + item.cost_usd, 0);
}

export function payloadsEqual(
  left: Record<string, string | number | boolean>,
  right: Record<string, string | number | boolean>,
): boolean {
  const keys = new Set([...Object.keys(left), ...Object.keys(right)]);
  for (const key of keys) {
    if (String(left[key]) !== String(right[key])) return false;
  }
  return true;
}

export function stepDetail(output: Record<string, unknown> | null | undefined, skipped?: boolean): string {
  if (skipped) return "not called";
  if (!output) return "";
  if (typeof output.intent === "string") {
    const workspace = output.workspace_id ? ` · ${output.workspace_id}` : "";
    return `${output.intent}${workspace}`;
  }
  if (typeof output.count === "number") return `${output.count} chunks`;
  if (Array.isArray(output.kept)) {
    const dropped = Array.isArray(output.dropped) ? output.dropped.length : 0;
    return `kept ${output.kept.length} · dropped ${dropped}`;
  }
  if (typeof output.excerpt === "string") return output.excerpt;
  if (typeof output.tool === "string" && typeof output.reference === "string") {
    return `${output.tool} · ${output.reference}`;
  }
  if (typeof output.tool === "string") return output.tool;
  if (typeof output.action === "string") return output.action;
  if (typeof output.status === "string") return output.status;
  return "";
}
