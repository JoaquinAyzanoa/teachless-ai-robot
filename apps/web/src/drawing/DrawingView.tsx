import { useEffect, useRef, useState } from "react";
import { drawingUrl, request } from "../api/session";
import { dimensionLabel } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { dimensionSegments, HIGHLIGHTER_WIDTH, markerHits, pointInView, type SelectionSegment } from "./hitTest";

export type Drawing = {
  auto_open?: boolean;
  requested_in_chat?: boolean;
  source_id: string; revision_id: string; drawing_id: string; mapping_id: string; mesh_id: string;
};
export type VariantDrawing = Drawing & {
  parent_revision: string; base_revision?: string; label: string; before_mm: number; after_mm: number;
  dependent_dimension?: { parameter_id: "depth" | "floor-thickness"; before_mm: number; after_mm: number };
};
export type Dimension = {
  dimension_id: string; feature_id: string; parameter_id: string; view_id: string;
  label: string; value_mm: number; hit_box: [number, number, number, number];
  reference_options: string[];
  selection_segments?: SelectionSegment[];
};
export type DrawingMap = { sheet_version?: number; revision_id: string; width: number; height: number; dimensions: Dimension[] };
export type DrawingMark =
  | { kind: "dimension"; dimension: Dimension }
  | { kind: "ambiguous"; dimensions: Dimension[] }
  | { kind: "unmatched" };
export type MarkedDrawing = { drawing: Drawing; mark: DrawingMark };

export function DrawingView({ drawing, display = drawing, session, copy, mark, onMark }: {
  drawing: Drawing; display?: Pick<Drawing, "drawing_id" | "mapping_id">;
  session: string; copy: Copy; mark?: DrawingMark; onMark: (mark: DrawingMark) => void;
}) {
  const [layout, setLayout] = useState<{ id: string; map: DrawingMap; segments: ReturnType<typeof dimensionSegments> } | null>(null);
  const activeLayout = layout?.id === display.mapping_id ? layout : null;
  const focus = mark?.kind === "dimension" ? mark.dimension.dimension_id : null;
  const [zoom, setZoom] = useState(1);
  const [stroke, setStroke] = useState<DOMPoint[]>([]);
  const marking = useRef<{ pointerId: number; points: DOMPoint[] } | null>(null);
  const [error, setError] = useState(false);
  const svgUrl = drawingUrl(session, display.drawing_id);
  useEffect(() => {
    const controller = new AbortController();
    setError(false);
    const options = { signal: controller.signal };
    const sheet = fetch(svgUrl, options).then((response) => response.ok ? response.text() : "").catch(() => "");
    const mapping = request<DrawingMap>(`/sessions/${session}/artifacts/${display.mapping_id}`, options);
    Promise.all([mapping, sheet]).then(([model, source]) => {
      if (controller.signal.aborted) return;
      setLayout({ id: display.mapping_id, map: model, segments: dimensionSegments(source, model.dimensions) });
      if (model.sheet_version !== 2 && display.mapping_id === drawing.mapping_id && /^[a-f0-9]{32}$/.test(drawing.drawing_id)) {
        void request(`/sessions/${session}/drawings/${drawing.drawing_id}/refresh`, {
          method: "POST",
        }).catch(() => undefined);
      }
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [display.mapping_id, drawing.mapping_id, drawing.drawing_id, session, svgUrl]);
  if (error) return <p role="alert">{copy.actionError}</p>;
  if (!activeLayout || activeLayout.map.revision_id !== drawing.revision_id) return <p>{copy.connect}</p>;
  const { map, segments } = activeLayout;

  return <div className="drawing-view">
    <div className="drawing-toolbar">
      <button className="btn sm" onClick={() => setZoom(1)}>{copy.fitDrawing}</button>
      <button className="btn sm" title={copy.zoomOut} disabled={zoom === 1} onClick={() => setZoom(Math.max(1, zoom - .25))}>−</button>
      <output>{Math.round(zoom * 100)}%</output>
      <button className="btn sm" title={copy.zoomIn} disabled={zoom === 3} onClick={() => setZoom(Math.min(3, zoom + .25))}>+</button>
      <a className="btn sm" href={svgUrl} download="drawing.svg">{copy.downloadDrawing}</a>
    </div>
    <div className="drawing-paper">
      <svg viewBox={`0 0 ${map.width} ${map.height}`} style={{ width: `${zoom * 100}%` }}
        aria-label={copy.drawing}
        onPointerDown={(event) => {
          if (event.button !== 0 || marking.current) return;
          const point = pointInView(event.currentTarget, event.clientX, event.clientY);
          if (!point) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          marking.current = { pointerId: event.pointerId, points: [point] };
          setStroke([point]);
        }}
        onPointerMove={(event) => {
          if (marking.current?.pointerId !== event.pointerId) return;
          const point = pointInView(event.currentTarget, event.clientX, event.clientY);
          if (point) { marking.current.points.push(point); setStroke([...marking.current.points]); }
        }}
        onLostPointerCapture={(event) => {
          if (marking.current?.pointerId !== event.pointerId) return;
          marking.current = null;
          setStroke([]);
        }}
        onPointerUp={(event) => {
          if (marking.current?.pointerId !== event.pointerId) return;
          const points = marking.current.points;
          marking.current = null;
          const point = pointInView(event.currentTarget, event.clientX, event.clientY);
          if (point) points.push(point);
          const matrix = event.currentTarget.getScreenCTM();
          const scale = matrix && Math.hypot(matrix.a, matrix.b);
          if (!scale) return;
          const hits = markerHits(points, map.dimensions, segments, HIGHLIGHTER_WIDTH / (2 * scale));
          setStroke(points);
          onMark(hits.length === 1 ? { kind: "dimension", dimension: hits[0] }
            : hits.length ? { kind: "ambiguous", dimensions: hits } : { kind: "unmatched" });
        }}>
        <image href={svgUrl} width={map.width} height={map.height} />
        {map.dimensions.map((dimension) => {
          const [x, y, width, height] = dimension.hit_box;
          return <rect key={dimension.dimension_id} x={x} y={y} width={width} height={height}
            role="button" aria-label={`${dimensionLabel(dimension.label)} ${dimension.value_mm} mm`}
            aria-pressed={focus === dimension.dimension_id}
            fill={focus === dimension.dimension_id ? "var(--selection-fill)" : "transparent"}
            stroke={focus === dimension.dimension_id ? "var(--blue)" : "transparent"}
            tabIndex={0}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                setStroke([]);
                onMark({ kind: "dimension", dimension });
              }
            }} />;
        })}
        {stroke.length > 1 && (mark || marking.current) && <polyline className="drawing-highlighter"
          points={stroke.map(({ x, y }) => `${x},${y}`).join(" ")} fill="none"
          stroke={mark?.kind === "unmatched" && !marking.current ? "var(--bad-t)" : "var(--warn)"}
          strokeWidth={HIGHLIGHTER_WIDTH} strokeOpacity=".42" vectorEffect="non-scaling-stroke"
          strokeLinecap="round" strokeLinejoin="round" pointerEvents="none" />}
      </svg>
    </div>
  </div>;
}
