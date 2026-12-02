import { lazy, Suspense, useEffect, useState } from "react";
import { artifactUrl } from "../api/session";
import { geometryReason } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import type { MeshData } from "./mesh";

const PartViewer = lazy(() => import("./PartViewer").then(({ PartViewer }) => ({ default: PartViewer })));

export type Reconstruction = {
  source_id: string; revision_id: string; original_mesh: string; mesh: string; passed: boolean;
  comparison: {
    worst_point_mm: [number, number, number] | null;
    discrepancies: { reason: string; expected_mm?: number; actual_mm?: number }[];
    source_to_model?: { distance_mm: number };
    model_to_source?: { distance_mm: number };
  };
};

export function Comparison({ session, result, copy }: {
  session: string; result: Reconstruction; copy: Copy;
}) {
  const [shapes, setShapes] = useState<[MeshData, MeshData] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    Promise.all([result.original_mesh, result.mesh].map(async (id) => {
      const response = await fetch(artifactUrl(session, id), { signal: controller.signal });
      if (!response.ok) throw new Error("Mesh is unavailable");
      return response.json() as Promise<MeshData>;
    })).then(([original, variant]) => {
      if (!controller.signal.aborted) setShapes([original, variant]);
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [session, result.original_mesh, result.mesh]);
  const report = result.comparison;
  const distance = Math.max(report.source_to_model?.distance_mm ?? 0, report.model_to_source?.distance_mm ?? 0);
  return <div className="comparison">
    <strong>{copy.original} <span className="blue-marker">●</span> · {copy.reconstruction} <span className="red-marker">●</span></strong>
    <p>{copy.measuredDifference} · {distance.toFixed(2)} mm</p>
    {report.discrepancies.map((item, index) => <p key={index}>{geometryReason(item.reason, copy)}
      {item.expected_mm != null && item.actual_mm != null ? ` · ${item.expected_mm} → ${item.actual_mm} mm` : ""}</p>)}
    {error ? <p role="alert">{copy.viewerError}</p> : shapes
      ? <Suspense fallback={<p>{copy.preparingMesh}</p>}>
        <PartViewer data={shapes[0]} overlay={shapes[1]} focus={report.worst_point_mm} copy={copy} />
      </Suspense> : <p>{copy.preparingMesh}</p>}
  </div>;
}
