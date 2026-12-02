import { useEffect, useRef, useState } from "react";
import { artifactUrl, request } from "../api/session";
import type { Copy } from "../i18n/text";
import { markerHits, pointInView } from "./hitTest";

export type Drawing = {
  auto_open?: boolean;
  source_id: string; revision_id: string; drawing_id: string; mapping_id: string; mesh_id: string;
};
export type Dimension = {
  dimension_id: string; feature_id: string; parameter_id: string; view_id: string;
  label: string; value_mm: number; hit_box: [number, number, number, number];
  reference_options: string[];
};
export type DrawingMap = { revision_id: string; width: number; height: number; dimensions: Dimension[] };

export function DrawingView({ drawing, session, copy, onSelect }: {
  drawing: Drawing; session: string; copy: Copy; onSelect?: (dimension: Dimension) => void;
}) {
  const [map, setMap] = useState<DrawingMap | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [stroke, setStroke] = useState<DOMPoint[]>([]);
  const [candidates, setCandidates] = useState<Dimension[]>([]);
  const marking = useRef<DOMPoint[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    request<DrawingMap>(`/sessions/${session}/artifacts/${drawing.mapping_id}`, {
      signal: controller.signal,
    }).then((model) => {
      if (!controller.signal.aborted) setMap(model);
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [drawing.mapping_id, session]);
  if (error) return <p role="alert">{copy.actionError}</p>;
  if (!map || map.revision_id !== drawing.revision_id) return <p>{copy.connect}</p>;

  function select(dimension: Dimension) {
    setFocus(dimension.dimension_id);
    setCandidates([]);
    onSelect?.(dimension);
  }

  return <div className="sketch-view">
    <div className="actions">
      <button onClick={() => setZoom(Math.max(1, zoom - .25))}>−</button>
      <span>{Math.round(zoom * 100)}%</span>
      <button onClick={() => setZoom(Math.min(3, zoom + .25))}>+</button>
      <span>{drawing.revision_id}</span>
    </div>
    <div className="sketch-scroll">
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
        <image href={artifactUrl(session, drawing.drawing_id)} width={map.width} height={map.height} />
        {map.dimensions.map((dimension) => {
          const [x, y, width, height] = dimension.hit_box;
          return <rect key={dimension.dimension_id} x={x} y={y} width={width} height={height}
            role="button" aria-label={`${dimension.label} ${dimension.value_mm} mm`}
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
        {dimension.label} · {dimension.value_mm} mm
      </button>)}
    </div>}
  </div>;
}
