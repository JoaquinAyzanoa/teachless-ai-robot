import { useEffect, useState } from "react";
import { artifactUrl, request } from "../api/session";
import type { Copy } from "../i18n/text";

export type Drawing = {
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
        aria-label={copy.drawing}>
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
      </svg>
    </div>
  </div>;
}
