import {
  Background,
  Controls,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import { useMemo } from "react";

import type { EvidenceIndexEntry } from "./api";

import "@xyflow/react/dist/style.css";

const TYPE_RANK: Record<string, number> = {
  decision: 0,
  agent: 1,
  project: 1,
  trace: 1,
  decision_content: 2,
  span: 2,
  evidence: 3,
  ledger_event: 3,
  payload_gap: 3,
};

const NODE_WIDTH = 200;
const COLUMN_GAP = 280;
const ROW_GAP = 64;

function columnFor(type: string): number {
  return TYPE_RANK[type] ?? 2;
}

export function EvidenceGraph({ entries }: { entries: EvidenceIndexEntry[] }) {
  const { nodes, edges } = useMemo(() => {
    const columns = new Map<number, number>();
    const nodes: Node[] = entries.map((entry) => {
      const column = columnFor(entry.type);
      const row = columns.get(column) ?? 0;
      columns.set(column, row + 1);
      return {
        id: entry.id,
        position: { x: column * COLUMN_GAP, y: row * ROW_GAP },
        data: {
          label: (
            <div className="text-left">
              <p className="text-[10px] tracking-wide text-neutral-500 uppercase">{entry.type}</p>
              <p className="max-w-[180px] truncate text-xs font-medium text-neutral-900">
                {entry.label}
              </p>
              {entry.redacted ? (
                <p className="text-[10px] text-amber-700">contains redacted content</p>
              ) : null}
            </div>
          ),
        },
        style: {
          width: NODE_WIDTH,
          borderRadius: 8,
          border: "1px solid #d8d6cf",
          background: "#fffdf8",
          padding: 8,
        },
        connectable: false,
        draggable: false,
      };
    });

    const byType = (type: string) => entries.filter((entry) => entry.type === type).map((e) => e.id);
    const edges: Edge[] = [];
    const decisionIds = byType("decision");
    const traceIds = byType("trace");
    const spanIds = byType("span");
    const evidenceIds = byType("evidence");
    const ledgerIds = byType("ledger_event");
    const contentIds = byType("decision_content");
    const gapIds = byType("payload_gap");
    const agentIds = byType("agent");
    const projectIds = byType("project");

    const push = (source: string, target: string, label?: string) => {
      edges.push({
        id: `${source}-${target}`,
        source,
        target,
        ...(label === undefined ? {} : { label }),
        animated: false,
        style: { stroke: "#8a8578" },
      });
    };
    const decision = decisionIds[0];
    if (decision !== undefined) {
      for (const target of [...traceIds, ...agentIds, ...projectIds, ...contentIds, ...gapIds]) {
        push(decision, target);
      }
      for (const target of evidenceIds) {
        push(decision, target, "indexed");
      }
      for (const target of ledgerIds) {
        push(decision, target, "recorded by");
      }
    }
    const spanIdToEvidence = new Map(
      entries
        .filter((entry) => entry.type === "span" && entry.span_id)
        .map((entry) => [entry.span_id as string, entry.id]),
    );
    for (const entry of entries) {
      if (entry.type !== "span" || !entry.parent_span_id) {
        continue;
      }
      const parent = spanIdToEvidence.get(entry.parent_span_id);
      if (parent !== undefined) {
        push(parent, entry.id, "child");
      } else if (decision !== undefined) {
        push(decision, entry.id);
      }
    }
    if (spanIds.length > 0 && traceIds[0] !== undefined) {
      for (const span of spanIds) {
        if (!entries.find((entry) => entry.id === span)?.parent_span_id) {
          push(traceIds[0], span);
        }
      }
    }
    return { nodes, edges };
  }, [entries]);

  return (
    <figure className="rounded-lg border border-hairline bg-surface shadow-elev-1">
      <figcaption className="border-b border-hairline px-4 py-2 text-xs font-medium text-muted">
        Evidence graph · {entries.length} item(s), {edges.length} link(s) · drag nodes to explore
      </figcaption>
      <div className="h-80">
        <ReactFlow nodes={nodes} edges={edges} fitView>
          <Background />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <details className="border-t border-hairline px-4 py-2">
        <summary className="cursor-pointer text-xs text-muted">
          Accessible view: evidence items and their connections
        </summary>
        <ul className="mt-2 flex flex-col gap-1 text-xs">
          {entries.map((entry) => {
            const linked = edges
              .filter((edge) => edge.source === entry.id || edge.target === entry.id)
              .map((edge) => (edge.source === entry.id ? edge.target : edge.source));
            return (
              <li key={entry.id} className="text-muted">
                <span className="font-medium text-ink">
                  {entry.type}: {entry.label}
                </span>{" "}
                <span className="font-mono">{entry.id}</span>
                {linked.length > 0 ? ` → ${linked.join(", ")}` : " (no links)"}
              </li>
            );
          })}
        </ul>
      </details>
    </figure>
  );
}
