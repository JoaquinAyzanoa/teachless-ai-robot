import cytoscape from "cytoscape";
import { brandColor } from "../brand/color";
import { useEffect, useMemo, useRef, useState } from "react";
import { artifactUrl, drawingUrl, request } from "../api/session";
import { contextLabel, displayExplanation, fieldLabel, frameLabel, pointLabel, scenarioLabel } from "../i18n/labels";
import { formula, type Expr } from "../rules/formula";
import { capabilityDetail, capabilityLabel, type CapabilityCheck } from "../rules/capability";
import type { Copy } from "../i18n/text";

type EvidenceNode = {
  id: string; label: string; type: string; frame?: string;
  artifact_id?: string; dimension_id?: string; view?: string; xyz_mm?: number[]; previous_mm?: number;
  value_mm?: number; expected_mm?: number; formula?: string; reason?: string; context?: string;
  source_kind?: "demo_validation" | "plant_procedure";
} & Partial<CapabilityCheck>;
type Evidence = {
  status: "pending" | "ready"; root_id: string; nodes: EvidenceNode[];
  edges: { id: string; source: string; target: string; label: string }[];
};

const nodeKinds: Record<string, keyof Copy> = {
  Calculation: "calculation", Policy: "cellPolicy", SimulationBatch: "scenarios", Rule: "rule",
  Decision: "decision", Dimension: "measuredDimension", Parameter: "parameter", Feature: "feature",
  PartRevision: "partGeometry", Measurement: "measuredDimension", HistoricalProgram: "historicalExample",
  SourceEvent: "sourceEvent", AgentMemory: "memory", Assignment: "activity",
  RecoveryProcedure: "gradualGrip",
};

function nodeLabel(node: EvidenceNode, copy: Copy) {
  if (node.type === "ProcedureSource") return node.source_kind === "plant_procedure" ? copy.plantProcedure : copy.demoValidation;
  if (node.type === "CapabilityCheck") {
    const check = node as CapabilityCheck;
    return `${capabilityLabel(check, copy)} · ${scenarioLabel(check.scenario_id, copy)}`;
  }
  if (node.type === "Point") return pointLabel(node.label, copy);
  if (node.type === "Frame") return frameLabel(node.label, copy);
  const kind = nodeKinds[node.type] ?? "evidenceNode";
  return ["Calculation", "Dimension", "Parameter", "Measurement"].includes(node.type)
    ? fieldLabel(node.label, copy, kind) : copy[kind];
}

function viewLabel(view: string, copy: Copy) {
  if (view === "top") return copy.topView;
  if (view === "front") return copy.frontView;
  if (view === "right") return copy.rightView;
  const section = /^section-(\d+)$/.exec(view);
  return section ? `${copy.section} ${section[1]}` : undefined;
}

function readFormula(value: string, copy: Copy) {
  try { return formula(JSON.parse(value) as Expr, copy); }
  catch { return undefined; }
}

export type EvidenceTarget =
  | { kind: "point"; candidate: string; point: string }
  | { kind: "memory"; memory: string };

export function PointGraph({ target, session, copy }: {
  target: EvidenceTarget; session: string; copy: Copy;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<Evidence | null>(null);
  const [selected, setSelected] = useState<EvidenceNode | null>(null);
  const [error, setError] = useState(false);
  const labels = useMemo(() => {
    const nodes = data?.nodes ?? [];
    const names = nodes.map((node) => nodeLabel(node, copy));
    const totals = new Map<string, number>();
    const seen = new Map<string, number>();
    for (const name of names) totals.set(name, (totals.get(name) ?? 0) + 1);
    return new Map(nodes.map((node, index) => {
      const name = names[index];
      const count = (seen.get(name) ?? 0) + 1;
      seen.set(name, count);
      return [node.id, totals.get(name) === 1 ? name : `${name} ${count}`];
    }));
  }, [data, copy]);
  const path = target.kind === "point"
    ? `/sessions/${session}/candidates/${target.candidate}/points/${target.point}/evidence`
    : `/sessions/${session}/memories/${encodeURIComponent(target.memory)}/evidence`;

  useEffect(() => {
    const controller = new AbortController();
    let retry: ReturnType<typeof setTimeout>;
    function load() {
      request<Evidence>(path, { signal: controller.signal }).then((graph) => {
        if (controller.signal.aborted) return;
        setData(graph);
        setSelected(graph.nodes?.find((node) => node.id === graph.root_id) ?? null);
        if (graph.status === "pending") retry = setTimeout(load, 750);
      }).catch(() => { if (!controller.signal.aborted) setError(true); });
    }
    load();
    return () => { controller.abort(); clearTimeout(retry); };
  }, [path]);

  useEffect(() => {
    if (!panel.current || data?.status !== "ready") return;
    const instance = cytoscape({
      container: panel.current,
      elements: [
        ...data.nodes.map((node) => ({ data: {
          id: node.id, type: node.type, status: node.passed === false ? "blocked" : "passed",
          label: node.scenario_id ? scenarioLabel(node.scenario_id, copy).replace(`${copy.tray} `, "") : labels.get(node.id),
        } })),
        ...data.edges.map((edge) => ({ data: edge })),
      ],
      style: [
        { selector: "node", style: {
          "background-color": brandColor("--blue"), color: brandColor("--ink"), label: "data(label)", "text-wrap": "ellipsis",
          "text-max-width": "130px", "font-size": 11, "text-margin-y": 8, "text-valign": "bottom",
        }},
        { selector: "node[type = 'CapabilityCheck']", style: { "text-max-width": "76px", "background-color": brandColor("--ok-t") } },
        { selector: "node[type = 'CapabilityCheck'][status = 'blocked']", style: { "background-color": brandColor("--bad-t") } },
        { selector: "node[type = 'Point']", style: { "background-color": brandColor("--navy"), width: 42, height: 42 } },
        { selector: "edge", style: { width: 1.5, "line-color": brandColor("--mute"), "target-arrow-shape": "triangle",
          "target-arrow-color": brandColor("--mute"), "curve-style": "bezier" } },
        { selector: ":selected", style: { "border-width": 3, "border-color": brandColor("--cyan") } },
      ],
      layout: { name: "breadthfirst", directed: true, roots: [data.root_id], padding: 28 },
      maxZoom: 2.5,
    });
    instance.getElementById(data.root_id).select();
    instance.on("tap", "node", ({ target }) => setSelected(data.nodes.find((node) => node.id === target.id()) ?? null));
    return () => { instance.destroy(); };
  }, [data, labels, copy]);

  if (error) return <p role="alert">{copy.actionError}</p>;
  if (data?.status !== "ready") return <p role="status">{copy.evidencePending}</p>;
  const selectedFrame = selected?.frame && frameLabel(selected.frame, copy);
  const selectedView = selected?.view && viewLabel(selected.view, copy);
  const capability = selected?.type === "CapabilityCheck" ? selected as CapabilityCheck : null;
  const sourceUrl = selected?.artifact_id
    ? selected.dimension_id
      ? drawingUrl(session, selected.artifact_id) + `#inspect-${encodeURIComponent(selected.dimension_id)}`
      : artifactUrl(session, selected.artifact_id)
    : undefined;
  return <section className="graph-view" aria-label={copy.evidence}>
    <div ref={panel} className="graph-canvas" />
    <label>{copy.evidenceNode}<select value={selected?.id ?? data.root_id}
      onChange={(event) => setSelected(data.nodes.find((node) => node.id === event.target.value) ?? null)}>
      {data.nodes.map((node) => <option key={node.id} value={node.id}>{labels.get(node.id)}</option>)}
    </select></label>
    {selected && <div className="card">
      <strong>{labels.get(selected.id)}</strong>
      {capability && <p>{capability.passed ? copy.passed : copy.checkBlocked} · {capabilityDetail(capability, copy)}</p>}
      {(selectedFrame || selectedView) && <p>{[selectedFrame, selectedView].filter(Boolean).join(" · ")}</p>}
      {selected.xyz_mm && <p>{selected.xyz_mm.join(", ")} mm</p>}
      {selected.previous_mm != null && <span>{selected.previous_mm} → </span>}
      {selected.value_mm != null && <span>{selected.value_mm} mm</span>}
      {selected.expected_mm != null && <p>{copy.expected} · {selected.expected_mm} mm</p>}
      {selected.context && <p>{contextLabel(selected.context, copy)}</p>}
      {selected.reason && <p>{displayExplanation(selected.reason)}</p>}
      {selected.type === "AgentMemory" && <p>{displayExplanation(selected.label)}</p>}
      {selected.formula && <p>{readFormula(selected.formula, copy)}</p>}
      {sourceUrl && <p><a href={sourceUrl} target="_blank" rel="noreferrer">{copy.openSource}</a></p>}
    </div>}
  </section>;
}
