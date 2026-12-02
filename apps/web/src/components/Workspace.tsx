import { lazy, Suspense, useEffect, useState } from "react";
import { artifactUrl, type Attachment, type SessionEvent } from "../api/session";
import type { Copy } from "../i18n/text";
import { custom } from "../state/sessionReducer";
import { SketchOverlay, type Sketch } from "../sketch/SketchOverlay";
import type { MeshData } from "../viewer/mesh";

const PartViewer = lazy(() => import("../viewer/PartViewer").then(({ PartViewer }) => ({ default: PartViewer })));

export function Workspace({ copy, session, attachment, events, sketchFocus }: {
  copy: Copy; session: string; attachment: Attachment | null; events: SessionEvent[]; sketchFocus: string | null;
}) {
  const meshId = events.map(({ event }) => custom(event, "mesh.ready"))
    .reverse().find((value) => value?.source_id && value.source_id === attachment?.artifact_id)?.artifact_id as string | undefined;
  const previewJob = events.find(({ event }) => {
    const queued = custom(event, "job.queued");
    return queued?.operation === "preview_step" && queued.artifact_id === attachment?.artifact_id;
  });
  const jobId = (previewJob?.event.metadata as { jobId?: string } | undefined)?.jobId;
  const lastRun = jobId && [...events].reverse().find(({ event }) =>
    (event.metadata as { jobId?: string } | undefined)?.jobId === jobId &&
    ["RUN_STARTED", "RUN_ERROR", "RUN_FINISHED"].includes(event.type));
  const [mesh, setMesh] = useState<{ id: string; data: MeshData } | null>(null);
  const [face, setFace] = useState<string | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    setFace(null);
    setError(false);
    if (!meshId) return;
    const controller = new AbortController();
    fetch(artifactUrl(session, meshId), { signal: controller.signal }).then((response) => {
      if (!response.ok) throw new Error("Mesh is unavailable");
      return response.json();
    }).then((data: MeshData) => {
      if (!controller.signal.aborted) setMesh({ id: meshId, data });
    }).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, [meshId, session]);

  const sketch = events.map(({ event }) => custom(event, "sketch.ready"))
    .reverse().find((value) => value?.source_id && value.source_id === attachment?.artifact_id) as Sketch | undefined;
  const model = mesh?.id === meshId ? mesh?.data : null;
  return <section className="panel workspace" aria-label={copy.workspace}>
    <h2>{copy.workspace}</h2>
    {attachment ? <div className="artifact">
      <div className="artifact-header">
        <strong>{attachment.filename}</strong>
        <span>{copy.original} · {attachment.revision_id.slice(0, 15)}</span>
        {face && <span>{copy.face} {face}</span>}
      </div>
      {model ? <Suspense fallback={<div className="canvas">{copy.preparingMesh}</div>}>
          <PartViewer data={model} copy={copy} onFace={setFace} />
        </Suspense>
        : sketch ? <SketchOverlay sketch={sketch} session={session} fieldId={sketchFocus} copy={copy} />
        : <div className="canvas">
          {attachment.kind !== "step"
            ? <img src={artifactUrl(session, attachment.artifact_id)} alt={attachment.filename} />
            : <p>{error ? copy.viewerError : lastRun && lastRun.event.type === "RUN_ERROR" ? copy.stepError : copy.preparingMesh}</p>}
        </div>}
    </div> : <div className="canvas"><p>{copy.empty}</p></div>}
  </section>;
}
