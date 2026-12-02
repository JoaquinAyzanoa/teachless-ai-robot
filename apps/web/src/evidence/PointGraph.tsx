import cytoscape from "cytoscape";
import { useEffect, useRef, useState } from "react";
import { artifactUrl, request } from "../api/session";
import type { Copy } from "../i18n/text";

type EvidenceNode = {
  id: string; label: string; type: string; revision?: string; frame?: string;
  artifact_id?: string; dimension_id?: string; view?: string; xyz_mm?: number[]; previous_mm?: number;
  value_mm?: number; expected_mm?: number; formula?: string; reason?: string; context?: string;
};
type Evidence = {
  status: "pending" | "ready"; root_id: string; nodes: EvidenceNode[];
  edges: { id: string; source: string; target: string; label: string }[];
};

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
      elements: [...data.nodes.map((node) => ({ data: node })), ...data.edges.map((edge) => ({ data: edge }))],
      style: [
        { selector: "node", style: {
          "background-color": "#1a6ff0", label: "data(label)", "text-wrap": "ellipsis",
          "text-max-width": "130px", "font-size": 11, "text-margin-y": 8, "text-valign": "bottom",
        }},
        { selector: "node[type = 'Point']", style: { "background-color": "#0d2a52", width: 42, height: 42 } },
        { selector: "edge", style: { width: 1.5, "line-color": "#93b1cc", "target-arrow-shape": "triangle",
          "target-arrow-color": "#93b1cc", "curve-style": "bezier" } },
        { selector: ":selected", style: { "border-width": 3, "border-color": "#0a85d4" } },
      ],
      layout: { name: "breadthfirst", directed: true, roots: [data.root_id], padding: 45 },
      maxZoom: 2.5,
    });
    instance.getElementById(data.root_id).select();
    instance.on("tap", "node", ({ target }) => setSelected(target.data()));
    return () => { instance.destroy(); };
  }, [data]);

  if (error) return <p role="alert">{copy.actionError}</p>;
  if (data?.status !== "ready") return <p role="status">{copy.evidencePending}</p>;
  return <section className="graph-view" aria-label={copy.evidence}>
    <div ref={panel} className="graph-canvas" />
    <label>{copy.evidenceNode}<select value={selected?.id ?? data.root_id}
      onChange={(event) => setSelected(data.nodes.find((node) => node.id === event.target.value) ?? null)}>
      {data.nodes.map((node) => <option key={node.id} value={node.id}>{node.label}</option>)}
    </select></label>
    {selected && <div className="card">
      <strong>{selected.label}</strong>
      <p>{[selected.frame, selected.view, selected.revision].filter(Boolean).join(" · ")}</p>
      {selected.xyz_mm && <p>{selected.xyz_mm.join(", ")} mm</p>}
      {selected.previous_mm != null && <span>{selected.previous_mm} → </span>}
      {selected.value_mm != null && <span>{selected.value_mm} mm</span>}
      {selected.reason && <p>{selected.reason}</p>}
      {selected.context && <p>{selected.context}</p>}
      {selected.formula && <pre>{selected.formula}</pre>}
      {selected.artifact_id && <p><a
        href={artifactUrl(session, selected.artifact_id) +
          (selected.dimension_id ? `#inspect-${encodeURIComponent(selected.dimension_id)}` : "")}
        target="_blank" rel="noreferrer">{copy.openSource}</a></p>}
    </div>}
  </section>;
}
