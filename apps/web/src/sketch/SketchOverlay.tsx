import { useState } from "react";
import { artifactUrl } from "../api/session";
import type { Copy } from "../i18n/text";

export type Region = { xmin: number; ymin: number; xmax: number; ymax: number };
type Point = { x: number; y: number };
type DimensionGuide = { start: Point; end: Point; line_at?: Point | null; kind?: "distance" | "diameter" };
export type Missing = {
  field_id: string; feature_id: string; label: string; region: Region; allow_through: boolean;
  dimension_guide?: DimensionGuide | null;
};
export type Sketch = {
  review_id: string; source_id: string; image_id: string; artifact_id: string;
  image_size: [number, number]; missing: Missing[];
};

function DimensionOnPhoto({ guide, width, height }: { guide: DimensionGuide; width: number; height: number }) {
  const scale = ({ x, y }: Point) => ({ x: x * width, y: y * height });
  const start = scale(guide.start), end = scale(guide.end);
  const dx = end.x - start.x, dy = end.y - start.y;
  const length = Math.hypot(dx, dy);
  if (length === 0) return null;
  const ux = dx / length, uy = dy / length;
  const lineAt = guide.line_at && scale(guide.line_at);
  const offset = lineAt ? -uy * (lineAt.x - start.x) + ux * (lineAt.y - start.y) : 0;
  const a = { x: start.x - uy * offset, y: start.y + ux * offset };
  const b = { x: end.x - uy * offset, y: end.y + ux * offset };
  const size = Math.min(width * .008, length / 4);
  function arrow(tip: Point, direction: number) {
    const x = tip.x + direction * ux * size, y = tip.y + direction * uy * size;
    return `${tip.x},${tip.y} ${x - uy * size / 2},${y + ux * size / 2} ${x + uy * size / 2},${y - ux * size / 2}`;
  }
  return <g className="sketch-dimension" aria-hidden="true" data-testid="sketch-dimension">
    <line x1={start.x} y1={start.y} x2={a.x} y2={a.y} />
    <line x1={end.x} y1={end.y} x2={b.x} y2={b.y} />
    <line data-testid="sketch-dimension-line" x1={a.x} y1={a.y} x2={b.x} y2={b.y} />
    <polygon points={arrow(a, 1)} />
    <polygon points={arrow(b, -1)} />
    <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2} dy="-.5em" fontSize={width * .025}>
      {guide.kind === "diameter" ? "Ø?" : "?"}
    </text>
  </g>;
}

export function SketchOverlay({ sketch, session, fieldId, copy }: {
  sketch: Sketch; session: string; fieldId: string | null; copy: Copy;
}) {
  const [zoom, setZoom] = useState(1);
  const [width, height] = sketch.image_size;
  const field = sketch.missing.find((item) => item.field_id === fieldId) ?? sketch.missing[0];
  const region = field?.region;
  const guide = field?.dimension_guide;
  return <div className="sketch-view">
    <div className="actions">
      <button onClick={() => setZoom(Math.max(1, zoom - .25))}>−</button>
      <span>{Math.round(zoom * 100)}%</span>
      <button onClick={() => setZoom(Math.min(3, zoom + .25))}>+</button>
    </div>
    <div className="sketch-scroll">
      <svg viewBox={`0 0 ${width} ${height}`} style={{ width: `${zoom * 100}%` }}
        role="img" aria-label={copy.sketch}>
        <image href={artifactUrl(session, sketch.image_id)} width={width} height={height} />
        {guide ? <DimensionOnPhoto guide={guide} width={width} height={height} />
          : region && <rect data-testid="sketch-focus" x={region.xmin * width} y={region.ymin * height}
          width={(region.xmax - region.xmin) * width} height={(region.ymax - region.ymin) * height}
          fill="#1a6ff033" stroke="#1a6ff0" strokeWidth="2" vectorEffect="non-scaling-stroke" />}
      </svg>
    </div>
  </div>;
}
