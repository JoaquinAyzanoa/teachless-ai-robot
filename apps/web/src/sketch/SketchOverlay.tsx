import { useState } from "react";
import { artifactUrl } from "../api/session";
import type { Copy } from "../i18n/text";

export type Region = { xmin: number; ymin: number; xmax: number; ymax: number };
export type Missing = {
  field_id: string; feature_id: string; label: string; region: Region; allow_through: boolean;
};
export type Sketch = {
  review_id: string; source_id: string; image_id: string; artifact_id: string;
  image_size: [number, number]; missing: Missing[];
};

export function SketchOverlay({ sketch, session, fieldId, copy }: {
  sketch: Sketch; session: string; fieldId: string | null; copy: Copy;
}) {
  const [zoom, setZoom] = useState(1);
  const [width, height] = sketch.image_size;
  const region = sketch.missing.find((item) => item.field_id === fieldId)?.region;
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
        {region && <rect data-testid="sketch-focus" x={region.xmin * width} y={region.ymin * height}
          width={(region.xmax - region.xmin) * width} height={(region.ymax - region.ymin) * height}
          fill="#1a6ff033" stroke="#1a6ff0" strokeWidth="2" vectorEffect="non-scaling-stroke" />}
      </svg>
    </div>
  </div>;
}
