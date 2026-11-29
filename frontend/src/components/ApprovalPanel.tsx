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

const TOOLS: Record<string, string> = {
  issue_sla_credit: "Issue an SLA credit",
  issue_refund: "Issue a refund",
  schedule_account_deletion: "Schedule account deletion",
  change_plan: "Change the plan",
  create_export: "Create an export",
  decline_request: "Decline the request",
};

export function ApprovalPanel({
  state,
  busy,
  formError,
  onDecide,
  onCite,
}: {
  state: RunState;
  busy: boolean;
  formError: string | null;
  onDecide: (action: "approve" | "edit" | "reject", payload?: Proposal["payload"], reason?: string) => void;
  onCite: (id: string) => void;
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
  const invalid = Object.values(draft).some((value) => typeof value === "number" && !Number.isFinite(value));
  const panelState = waiting ? "waiting" : state.response ? "done" : "idle";
  const recorded = state.status === "rejected" ? "Rejected" : "Recorded";

  return (
    <section className={`panel approval is-${panelState}`} data-testid="approval-panel" data-state={panelState}>
      <header className="panel-head">
        <h2>{waiting ? "Your turn" : "Decision"}</h2>
        {proposal && <p className="panel-stat">{TOOLS[proposal.tool] ?? proposal.tool}</p>}
      </header>
      {!proposal && (
        <p className="empty">
          Side-effecting tools stop here. Nothing is written to the mock ledger until you approve or edit it.
        </p>
      )}
      {proposal && (
        <>
          {proposal.rewritten && (
            <p className="banner refusal">
              The guardrail refused the original tool call. Approving records that refusal. It does not run the side effect.
            </p>
          )}
          <p className="rationale">{proposal.rationale}</p>
          <div className="citations">
            {proposal.citations.map((id) => (
              <button key={id} type="button" className="cite" onClick={() => onCite(id)}>
                {id}
              </button>
            ))}
            {proposal.citations.length === 0 && <span className="cite missing">No citation</span>}
          </div>
          <form
            className="payload"
            onSubmit={(event) => {
              event.preventDefault();
              if (!waiting || invalid) return;
              if (dirty) onDecide("edit", draft);
              else onDecide("approve");
            }}
          >
            {Object.entries(draft).map(([key, value]) => {
              const proposed = proposal.payload[key];
              const changed = proposed !== value;
              return (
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
                      type={typeof proposed === "number" ? "number" : "text"}
                      value={Number.isNaN(value) ? "" : String(value)}
                      min={typeof proposed === "number" ? 0 : undefined}
                      disabled={!waiting || busy}
                      onChange={(event) => {
                        if (typeof proposed === "number") {
                          const raw = event.target.value;
                          setDraft({ ...draft, [key]: raw === "" ? Number.NaN : Number(raw) });
                          return;
                        }
                        setDraft({ ...draft, [key]: event.target.value });
                      }}
                    />
                  )}
                  {changed && <span className="overprint">Proposed {formatProposed(proposed)}</span>}
                </label>
              );
            })}
            {waiting && (
              <div className="decision-row">
                <button type="submit" className="primary" disabled={busy || invalid} data-testid="approve">
                  {proposal.rewritten ? "Record the refusal" : dirty ? "Approve edited action" : "Approve"}
                </button>
                <button
                  type="button"
                  className="ghost revert"
                  disabled={!dirty || busy}
                  onClick={() => setDraft({ ...proposal.payload })}
                >
                  Restore proposal
                </button>
                <label className="reject-inline">
                  <span>Reject with a reason</span>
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
            <div className={`final-note is-${state.status === "rejected" ? "rejected" : "recorded"}`} data-testid="final-note">
              <h3>{recorded}</h3>
              <p>{state.response}</p>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function formatProposed(value: string | number | boolean): string {
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}
