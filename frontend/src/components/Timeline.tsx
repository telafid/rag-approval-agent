import { stepDetail } from "../format";
import type { Step } from "../types";

export function Timeline({ steps }: { steps: Step[] }) {
  const end = steps.reduce((max, step) => Math.max(max, step.start + step.latency), 0) || 1;
  return (
    <section className="panel" data-testid="timeline">
      <header className="panel-head">
        <div>
          <p className="kicker">Waterfall</p>
          <h2>Steps and tools</h2>
        </div>
        <p className="panel-stat">{end > 1 ? `${end} ms` : "—"}</p>
      </header>
      <ol className="waterfall">
        {steps.length === 0 && <li className="empty">Each node and the mock tool land here with latency.</li>}
        {steps.map((step) => {
          const width = step.skipped ? 1.5 : Math.max(1.5, (step.latency / end) * 100);
          const offset = (step.start / end) * 100;
          return (
            <li key={`${step.seq}-${step.node}`}>
              <div className="wf-label">
                <span>{step.node}</span>
                <span>{step.skipped ? "skipped" : `${step.latency} ms`}</span>
              </div>
              <div className="wf-track">
                <span
                  className={step.skipped ? "wf-bar skipped" : step.node === "execute" ? "wf-bar tool" : "wf-bar"}
                  style={{ width: `${width}%`, marginLeft: `${offset}%` }}
                />
              </div>
              <p className="wf-detail">{stepDetail(step.output, step.skipped)}</p>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
