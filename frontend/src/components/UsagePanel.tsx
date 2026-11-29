import { formatCost, formatTokens, totalCost, totalTokens } from "../format";
import type { PublicConfig, Usage } from "../types";

export function UsagePanel({ usages, config }: { usages: Usage[]; config: PublicConfig | null }) {
  const groups = new Map<string, Usage>();
  for (const usage of usages) {
    const key = `${usage.model}|${usage.provider}`;
    const prev = groups.get(key);
    if (!prev) {
      groups.set(key, { ...usage });
      continue;
    }
    prev.input_tokens += usage.input_tokens;
    prev.output_tokens += usage.output_tokens;
    prev.cost_usd += usage.cost_usd;
  }
  const rows = [...groups.values()];
  const cloud = usages.some((usage) => usage.provider === "cloud");
  const replay = usages.some((usage) => usage.via === "replay" && usage.provider === "cloud");
  const rateIn = config?.price_input_per_mtok ?? 0;
  const rateOut = config?.price_output_per_mtok ?? 0;

  return (
    <section className="panel usage" data-testid="usage">
      <header className="panel-head">
        <div>
          <p className="kicker">Tokens</p>
          <h2>{formatTokens(totalTokens(usages))}</h2>
        </div>
        <p className="panel-stat">{formatCost(totalCost(usages), cloud ? "cloud" : "local")}</p>
      </header>
      <p className="rate">
        Cloud ${rateIn} / ${rateOut} per 1M in/out. Local stays $0.
      </p>
      <table>
        <thead>
          <tr>
            <th>Model</th>
            <th>In</th>
            <th>Out</th>
            <th>Cost</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={4} className="empty">
                Counts land as each model node finishes.
              </td>
            </tr>
          )}
          {rows.map((row) => (
            <tr key={`${row.model}-${row.provider}`}>
              <td>
                <span className="model-name">{row.model}</span>
                <span className="via">{row.provider === "cloud" ? "cloud" : "local"}</span>
              </td>
              <td>{formatTokens(row.input_tokens)}</td>
              <td>{formatTokens(row.output_tokens)}</td>
              <td>{formatCost(row.cost_usd, row.provider)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="fine">
        {replay
          ? "The cloud line is a notional cost on a recorded trace. Playing it does not call Ollama Cloud and does not bill you."
          : cloud
            ? "Ollama bills cloud models. This figure uses your configured notional rate, not an Ollama invoice."
            : "Local SLMs are shown at $0. Ollama Cloud is optional and billed."}
      </p>
    </section>
  );
}
