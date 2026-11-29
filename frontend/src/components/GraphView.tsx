import {
  Background,
  BackgroundVariant,
  Handle,
  Position,
  ReactFlow,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { useEffect, useMemo, useState } from "react";

import { PIPELINE, type ModelCard, type NodeId, type RunState } from "../types";

export interface AgentNodeData extends Record<string, unknown> {
  nodeId: NodeId;
  index: string;
  label: string;
  hint: string;
  status: string;
  meta: string;
}

type AgentNodeType = Node<AgentNodeData, "agent">;

function AgentNode({ data }: NodeProps<AgentNodeType>) {
  return (
    <div className={`agent-node is-${data.status}`} data-testid={`node-${data.nodeId}`} data-status={data.status}>
      {data.nodeId !== "classify" && <Handle type="target" position={Position.Left} />}
      <div className="agent-node-top">
        <span className="dot" />
        <span className="idx">{data.index}</span>
        <span className="hint">{data.hint}</span>
      </div>
      <div className="agent-node-label">{data.label}</div>
      <div className="agent-node-meta">{data.meta}</div>
      {data.nodeId !== "respond" && <Handle type="source" position={Position.Right} />}
    </div>
  );
}

const nodeTypes = { agent: AgentNode };

function shortModel(model: string | undefined): string {
  if (!model) return "—";
  if (model.length <= 18) return model;
  return model.replace("nomic-embed-text", "nomic-embed");
}

export function GraphView({
  nodes,
  models,
}: {
  nodes: RunState["nodes"];
  models: Record<string, ModelCard>;
}) {
  const flowNodes = useMemo<AgentNodeType[]>(
    () =>
      PIPELINE.map((spec, index) => {
        const state = nodes[spec.id];
        let meta = shortModel(models[spec.id]?.model);
        if (state.status === "waiting") meta = "Needs you";
        else if (state.status === "skipped") meta = "Skipped";
        else if (state.status === "done" && state.latencyMs != null) {
          meta = `${state.latencyMs} ms · ${shortModel(models[spec.id]?.model)}`;
        }
        return {
          id: spec.id,
          type: "agent",
          position: { x: index * 168, y: 28 },
          data: {
            nodeId: spec.id,
            index: String(index + 1).padStart(2, "0"),
            label: spec.label,
            hint: spec.hint,
            status: state.status,
            meta,
          },
          draggable: false,
          selectable: false,
          connectable: false,
        };
      }),
    [models, nodes],
  );

  const [narrow, setNarrow] = useState(() => window.matchMedia("(max-width: 1180px)").matches);
  useEffect(() => {
    const query = window.matchMedia("(max-width: 1180px)");
    const onChange = () => setNarrow(query.matches);
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);

  const edges = useMemo(
    () =>
      PIPELINE.slice(0, -1).map((spec, index) => {
        const target = PIPELINE[index + 1].id;
        const targetStatus = nodes[target].status;
        const hot = targetStatus === "active" || targetStatus === "waiting";
        const done = nodes[spec.id].status === "done" && targetStatus !== "idle";
        return {
          id: `${spec.id}-${target}`,
          source: spec.id,
          target,
          animated: hot,
          style: {
            stroke: hot ? "#e2a85c" : done ? "#9cbf7e" : "#3c4a40",
            strokeWidth: hot ? 2 : 1.4,
          },
        };
      }),
    [nodes],
  );

  return (
    <div className="graph-canvas" data-testid="graph">
      <ReactFlow
        nodes={flowNodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView={!narrow}
        minZoom={narrow ? 0.72 : 0.5}
        maxZoom={1.4}
        defaultViewport={narrow ? { x: 8, y: 8, zoom: 0.72 } : undefined}
        fitViewOptions={{ padding: 0.12 }}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        panOnDrag={narrow}
        zoomOnScroll={false}
        zoomOnPinch={false}
        zoomOnDoubleClick={false}
        proOptions={{ hideAttribution: false }}
      >
        <Background variant={BackgroundVariant.Dots} gap={18} size={1.1} color="rgba(226,168,92,0.18)" />
      </ReactFlow>
    </div>
  );
}
