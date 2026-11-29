import { useEffect, useRef, useState } from "react";

import { getJson, postJson, streamRun } from "./api";
import { ApprovalPanel } from "./components/ApprovalPanel";
import { ChunksPanel } from "./components/ChunksPanel";
import { GraphView } from "./components/GraphView";
import { Timeline } from "./components/Timeline";
import { UsagePanel } from "./components/UsagePanel";
import { initialState, reduce } from "./reducer";
import type { Example, Proposal, PublicConfig, RunState, ServerEvent } from "./types";

export function App() {
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [examples, setExamples] = useState<Example[]>([]);
  const [bootError, setBootError] = useState<string | null>(null);
  const [request, setRequest] = useState("");
  const [exampleId, setExampleId] = useState("");
  const [run, setRun] = useState<RunState>(initialState);
  const [deciding, setDeciding] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [cited, setCited] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      getJson<PublicConfig>("/api/config"),
      getJson<{ examples: Example[] }>("/api/examples"),
    ])
      .then(([nextConfig, nextExamples]) => {
        if (cancelled) return;
        setConfig(nextConfig);
        setExamples(nextExamples.examples);
        if (nextExamples.examples[0]) {
          setRequest(nextExamples.examples[0].request);
          setExampleId(nextExamples.examples[0].id);
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) setBootError(error instanceof Error ? error.message : "The API is not reachable.");
      });
    return () => {
      cancelled = true;
      abortRef.current?.abort();
    };
  }, []);

  function dispatch(event: ServerEvent) {
    setRun((current) => reduce(current, event));
  }

  async function onRun() {
    const text = request.trim();
    if (text.length < 3) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setFormError(null);
    setDeciding(false);
    setRun({ ...initialState(), status: "running", request: text });
    try {
      const started = await postJson<{ run_id: string }>("/api/runs", {
        request: text,
        example_id: exampleId || null,
      });
      dispatch({ type: "local_reset", runId: started.run_id, request: text });
      await streamRun(started.run_id, dispatch, controller.signal);
    } catch (error) {
      if (controller.signal.aborted) return;
      const message = error instanceof Error ? error.message : "The run failed.";
      dispatch({ type: "error", message });
    }
  }

  async function onDecide(
    action: "approve" | "edit" | "reject",
    payload?: Proposal["payload"],
    reason?: string,
  ) {
    if (!run.runId) return;
    setFormError(null);
    setDeciding(true);
    try {
      await postJson(`/api/runs/${run.runId}/decision`, { action, payload, reason });
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "The decision was refused.");
    } finally {
      setDeciding(false);
    }
  }

  function onStop() {
    abortRef.current?.abort();
    setRun((current) => ({ ...initialState(), request: current.request }));
    setDeciding(false);
  }

  const mode = run.mode ?? config?.mode ?? "demo";
  const streaming = run.status === "running";
  const waiting = run.status === "awaiting_approval";
  const running = streaming || waiting;
  const selected = examples.find((item) => item.id === exampleId);

  return (
    <div className={waiting ? "app is-waiting" : "app"}>
      <header className="top">
        <div className="brand">
          <h1>Telafid</h1>
        </div>
        <p className="lede">
          A RAG agent on small models. It retrieves Quillharbor policy — a fictional documentation
          host — proposes one ledger action, and stops until a person approves, edits, or rejects it.
        </p>
        <div className="status-pills">
          <span className={mode === "demo" ? "pill on" : "pill"} data-testid="mode-pill">
            {mode === "demo" ? "Demo replay" : "Live Ollama"}
          </span>
          {config && (
            <span className="pill">
              {config.ollama_reachable ? "Local Ollama reachable" : "No local daemon"}
            </span>
          )}
          {selected?.origin === "recorded" && (
            <span className="pill on" data-testid="provenance-pill">
              {selected.provenance_label || "recorded from real local runs"}
            </span>
          )}
          {selected?.hybrid && (
            <span className="pill warn" data-testid="hybrid-pill">
              Scripted hybrid · cloud is not called
            </span>
          )}
        </div>
      </header>

      <section className="request-bar">
        <label className="request-label" htmlFor="request">
          Operator request
        </label>
        <div className="request-row">
          <input
            id="request"
            value={request}
            disabled={running}
            onChange={(event) => {
              const value = event.target.value;
              setRequest(value);
              const match = examples.find((item) => item.request === value);
              setExampleId(match?.id ?? "");
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") void onRun();
            }}
          />
          {streaming ? (
            <button type="button" className="stop" data-testid="run-button" onClick={onStop}>
              Stop
            </button>
          ) : waiting ? (
            <p className="turn-flag" data-testid="run-button">Your turn</p>
          ) : (
            <button type="button" className="primary" data-testid="run-button" disabled={request.trim().length < 3} onClick={() => void onRun()}>
              Run
            </button>
          )}
        </div>
        {(bootError || run.error || run.warning) && (
          <p className={run.error || bootError ? "banner bad" : "banner"} role="status">
            {bootError || run.error || run.warning}
          </p>
        )}
        <div className="examples">
          {examples.map((item) => (
            <button
              key={item.id}
              type="button"
              data-testid={`example-${item.id}`}
              className={item.id === exampleId ? "chip on" : "chip"}
              disabled={running}
              onClick={() => {
                setRequest(item.request);
                setExampleId(item.id);
              }}
            >
              {item.title}
            </button>
          ))}
        </div>
      </section>

      <section className="graph-panel panel">
        <header className="panel-head">
          <h2>Where the run is</h2>
          <p className="panel-stat" role="status">{labelFor(run.status)}</p>
        </header>
        <GraphView nodes={run.nodes} models={displayModels(run, config)} />
      </section>

      <div className="bottom">
        <ChunksPanel chunks={run.chunks} cited={cited} />
        <div className="stack">
          <Timeline steps={run.steps} />
          <UsagePanel usages={run.usages} config={config} />
        </div>
        <ApprovalPanel
          state={run}
          busy={deciding}
          formError={formError}
          onDecide={(action, payload, reason) => void onDecide(action, payload, reason)}
          onCite={setCited}
        />
      </div>
    </div>
  );
}

function labelFor(status: RunState["status"]): string {
  switch (status) {
    case "idle":
      return "Idle";
    case "running":
      return "Running";
    case "awaiting_approval":
      return "Your turn";
    case "finished":
      return "Finished";
    case "rejected":
      return "Rejected";
    case "error":
      return "Error";
  }
}

function displayModels(run: RunState, config: PublicConfig | null): RunState["models"] {
  if (Object.keys(run.models).length > 0) return run.models;
  if (!config) return {};
  const models: RunState["models"] = {};
  for (const [node, spec] of Object.entries(config.nodes)) {
    models[node] = { model: spec.model, provider: spec.provider, via: "local" };
  }
  models.retrieve = { model: config.embed.model, provider: config.embed.provider, via: "local" };
  models.approval = { model: "human", provider: "local", via: "checkpoint" };
  models.execute = { model: "mock-ledger", provider: "local", via: "tool" };
  return models;
}
