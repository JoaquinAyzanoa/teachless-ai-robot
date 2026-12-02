import { useEffect, useRef, useState } from "react";
import { drawingUrl, request } from "../api/session";
import { dimensionLabel } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { markerHits, pointInView } from "./hitTest";

export type Drawing = {
  auto_open?: boolean;
  requested_in_chat?: boolean;
  source_id: string; revision_id: string; drawing_id: string; mapping_id: string; mesh_id: string;
};
export type Dimension = {
  dimension_id: string; feature_id: string; parameter_id: string; view_id: string;
  label: string; value_mm: number; hit_box: [number, number, number, number];
  reference_options: string[];
};
export type DrawingMap = { sheet_version?: number; revision_id: string; width: number; height: number; dimensions: Dimension[] };

export function DrawingView({ drawing, display = drawing, session, copy, onSelect }: {
  drawing: Drawing; display?: Pick<Drawing, "drawing_id" | "mapping_id">;
  session: string; copy: Copy; onSelect?: (dimension: Dimension) => void;
}) {
  const [layout, setLayout] = useState<{ id: string; map: DrawingMap } | null>(null);
  const map = layout?.id === display.mapping_id ? layout?.map : null;
  const [focus, setFocus] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [stroke, setStroke] = useState<DOMPoint[]>([]);
  const [candidates, setCandidates] = useState<Dimension[]>([]);
  const marking = useRef<DOMPoint[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setError(false);
    request<DrawingMap>(`/sessions/${session}/artifacts/${display.mapping_id}`, {
      signal: controller.signal,
    }).then((model) => {
      if (controller.signal.aborted) return;
      setLayout({ id: display.mapping_id, map: model });
      if (!model.sheet_version && display.mapping_id === drawing.mapping_id && /^[a-f0-9]{32}$/.test(drawing.drawing_id)) {
        // Create a presentation of the same STEP. Selection still uses the approved map ID.
        void request(`/sessions/${session}/drawings/${drawing.drawing_id}/refresh`, {
          method: "POST",
        }).catch(() => undefined);
      }
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [display.mapping_id, drawing.mapping_id, drawing.drawing_id, session]);
  if (error) return <p role="alert">{copy.actionError}</p>;
  if (!map || map.revision_id !== drawing.revision_id) return <p>{copy.connect}</p>;

  function select(dimension: Dimension) {
    setFocus(dimension.dimension_id);
    setCandidates([]);
    onSelect?.(dimension);
  }

  const svgUrl = drawingUrl(session, display.drawing_id);
  return <div className="drawing-view">
    <div className="drawing-toolbar">
      <strong>{copy.drawing}</strong>
      <button onClick={() => setZoom(1)}>{copy.fitDrawing}</button>
      <button title={copy.zoomOut} disabled={zoom === 1} onClick={() => setZoom(Math.max(1, zoom - .25))}>−</button>
      <output>{Math.round(zoom * 100)}%</output>
      <button title={copy.zoomIn} disabled={zoom === 3} onClick={() => setZoom(Math.min(3, zoom + .25))}>+</button>
      <a className="download" href={svgUrl} download="drawing.svg">{copy.downloadDrawing}</a>
    </div>
    <div className="drawing-paper">
      <svg viewBox={`0 0 ${map.width} ${map.height}`} style={{ width: `${zoom * 100}%` }}
        aria-label={copy.drawing}
        onPointerDown={(event) => {
          if (event.button !== 0 || (event.target as Element).getAttribute("role") === "button") return;
          const point = pointInView(event.currentTarget, event.clientX, event.clientY);
          if (!point) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          marking.current = [point];
          setStroke([point]);
        }}
        onPointerMove={(event) => {
          if (!marking.current) return;
          const point = pointInView(event.currentTarget, event.clientX, event.clientY);
          if (point) { marking.current.push(point); setStroke([...marking.current]); }
        }}
        onPointerCancel={() => { marking.current = null; setStroke([]); }}
        onPointerUp={() => {
          if (!marking.current || !map) return;
          const hits = markerHits(marking.current, map.dimensions);
          marking.current = null;
          if (hits.length === 1) select(hits[0]);
          else setCandidates(hits);
        }}>
        <image href={svgUrl} width={map.width} height={map.height} />
        {map.dimensions.map((dimension) => {
          const [x, y, width, height] = dimension.hit_box;
          return <rect key={dimension.dimension_id} x={x} y={y} width={width} height={height}
            role="button" aria-label={`${dimensionLabel(dimension.label)} ${dimension.value_mm} mm`}
            aria-pressed={focus === dimension.dimension_id}
            fill={focus === dimension.dimension_id ? "#1a6ff033" : "transparent"}
            stroke={focus === dimension.dimension_id ? "#1a6ff0" : "transparent"}
            tabIndex={0} onClick={() => select(dimension)}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                select(dimension);
              }
            }} />;
        })}
        <polyline points={stroke.map(({ x, y }) => `${x},${y}`).join(" ")}
          fill="none" stroke="#1a6ff0" strokeWidth="2" pointerEvents="none" />
      </svg>
    </div>
    {candidates.length > 1 && <div className="actions">
      {candidates.map((dimension) => <button key={dimension.dimension_id} onClick={() => select(dimension)}>
        {dimensionLabel(dimension.label)} · {dimension.value_mm} mm
      </button>)}
    </div>}
  </div>;
}
