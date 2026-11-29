import { useEffect, useState } from "react";

import { payloadsEqual } from "../format";
import type { Proposal, RunState } from "../types";

const LABELS: Record<string, string> = {
  workspace_id: "Workspace",
  amount_usd: "Amount (USD)",
  period: "Period",
  reason: "Reason",
  grace_days: "Grace days",
  plan: "Plan",
  seats: "Seats",
  effective: "Effective date",
  format: "Format",
  include_versions: "Include versions",
};

export function ApprovalPanel({
  state,
  busy,
  formError,
  onDecide,
}: {
  state: RunState;
  busy: boolean;
  formError: string | null;
  onDecide: (action: "approve" | "edit" | "reject", payload?: Proposal["payload"], reason?: string) => void;
}) {
  const proposal = state.proposal;
  const [draft, setDraft] = useState<Proposal["payload"]>({});
  const [rejectReason, setRejectReason] = useState("");
  const waiting = state.status === "awaiting_approval";

  useEffect(() => {
    setDraft(proposal ? { ...proposal.payload } : {});
    setRejectReason("");
  }, [proposal]);

  const dirty = proposal ? !payloadsEqual(proposal.payload, draft) : false;
  const panelState = waiting ? "waiting" : state.response ? "done" : "idle";

  return (
    <section className={`panel approval is-${panelState}`} data-testid="approval-panel" data-state={panelState}>
      <header className="panel-head">
        <div>
          <p className="kicker">Human checkpoint</p>
          <h2>{waiting ? "Approve the action" : "Decision"}</h2>
        </div>
        {proposal && (
          <span className={proposal.side_effect ? "pill warn" : "pill"}>{proposal.tool}</span>
        )}
      </header>
      {!proposal && (
        <p className="empty">
          Side-effecting tools stop here. Nothing is written to the mock ledger until you approve or edit it.
        </p>
      )}
      {proposal && (
        <>
          {proposal.rewritten && (
            <p className="banner">Guardrail rewrote this into a refusal. The original tool call was not grounded.</p>
          )}
          <p className="rationale">{proposal.rationale}</p>
          <div className="citations">
            {proposal.citations.map((id) => (
              <span key={id}>{id}</span>
            ))}
            {proposal.citations.length === 0 && <span>no citation</span>}
          </div>
          <form
            className="payload"
            onSubmit={(event) => {
              event.preventDefault();
              if (!waiting) return;
              if (dirty) onDecide("edit", draft);
              else onDecide("approve");
            }}
          >
            {Object.entries(draft).map(([key, value]) => (
              <label key={key}>
                <span>{LABELS[key] ?? key}</span>
                {typeof value === "boolean" ? (
                  <input
                    type="checkbox"
                    checked={value}
                    disabled={!waiting || busy}
                    onChange={(event) => setDraft({ ...draft, [key]: event.target.checked })}
                  />
                ) : (
                  <input
                    type={typeof value === "number" ? "number" : "text"}
                    value={String(value)}
                    disabled={!waiting || busy}
                    onChange={(event) => {
                      const next = typeof value === "number" ? Number(event.target.value) : event.target.value;
                      setDraft({ ...draft, [key]: next });
                    }}
                  />
                )}
              </label>
            ))}
            {waiting && (
              <div className="decision-row">
                <button type="submit" className="primary" disabled={busy} data-testid="approve">
                  {dirty ? "Approve edited action" : "Approve"}
                </button>
                <label className="reject-inline">
                  <span>Or reject with a reason</span>
                  <input
                    value={rejectReason}
                    onChange={(event) => setRejectReason(event.target.value)}
                    placeholder="Why this should not run"
                    onKeyDown={(event) => {
                      if (event.key !== "Enter") return;
                      event.preventDefault();
                      if (rejectReason.trim().length >= 3) onDecide("reject", undefined, rejectReason.trim());
                    }}
                  />
                </label>
                <button
                  type="button"
                  className="ghost"
                  data-testid="reject"
                  disabled={busy || rejectReason.trim().length < 3}
                  onClick={() => onDecide("reject", undefined, rejectReason.trim())}
                >
                  Reject
                </button>
              </div>
            )}
          </form>
          {formError && <p className="form-error">{formError}</p>}
          {state.response && (
            <div className="final-note" data-testid="final-note">
              <p className="kicker">{state.status === "rejected" ? "Rejected" : "Recorded"}</p>
              <p>{state.response}</p>
            </div>
          )}
        </>
      )}
    </section>
  );
}
