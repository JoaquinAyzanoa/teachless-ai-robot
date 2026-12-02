import { lazy, Suspense, useEffect, useState } from "react";
import { artifactUrl, command, type Attachment, type SessionEvent } from "../api/session";
import { dimensionLabel } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { custom, previouslyApprovedDrawings, unattendedDrawings } from "../state/sessionReducer";
import { SketchOverlay, type Sketch } from "../sketch/SketchOverlay";
import { ScenarioGrid, type Batch } from "../simulation/ScenarioGrid";
import type { EvidenceTarget } from "../evidence/PointGraph";
import { DrawingView, type Dimension, type Drawing } from "../drawing/DrawingView";
import { Comparison, type Reconstruction } from "../viewer/Comparison";
import type { MeshData } from "../viewer/mesh";
import type { ConfirmedGrasp, GraspBinding } from "../viewer/GraspReview";

const RobotPlayback = lazy(() => import("../viewer/RobotPlayback").then(({ RobotPlayback }) => ({ default: RobotPlayback })));
const PointGraph = lazy(() => import("../evidence/PointGraph").then(({ PointGraph }) => ({ default: PointGraph })));
const GraspReview = lazy(() => import("../viewer/GraspReview").then(({ GraspReview }) => ({ default: GraspReview })));
const PartViewer = lazy(() => import("../viewer/PartViewer").then(({ PartViewer }) => ({ default: PartViewer })));

function latestJobEvent(events: SessionEvent[], operation: string, artifactId: string | undefined) {
  const queued = [...events].reverse().find(({ event }) => {
    const job = custom(event, "job.queued");
    return job?.operation === operation && job.artifact_id === artifactId;
  });
  const id = (queued?.event.metadata as { jobId?: string } | undefined)?.jobId;
  return id ? [...events].reverse().find(({ event }) =>
    (event.metadata as { jobId?: string } | undefined)?.jobId === id &&
    ["RUN_STARTED", "RUN_ERROR", "RUN_FINISHED"].includes(event.type))?.event ?? queued?.event : undefined;
}

export function Workspace({ copy, session, attachment, events, sketchFocus, revision, onDimension, evidence, closeEvidence }: {
  copy: Copy; session: string; attachment: Attachment | null; events: SessionEvent[]; sketchFocus: string | null; revision: string | null;
  evidence: EvidenceTarget | null; closeEvidence: () => void;
  onDimension: (drawing: Drawing, dimension: Dimension) => void;
}) {
  const originalMeshId = events.map(({ event }) => custom(event, "mesh.ready"))
    .reverse().find((value) => value?.source_id && value.source_id === attachment?.artifact_id)?.artifact_id as string | undefined;
  const preview = latestJobEvent(events, "preview_step", attachment?.artifact_id);
  const drawingJob = latestJobEvent(events, "chat", attachment?.artifact_id);
  const uploadIndex = attachment ? events.findIndex(({ event }) =>
    custom(event, "artifact.uploaded")?.artifact_id === attachment.artifact_id) : -1;
  const attachmentEvents = events.slice(uploadIndex + 1);
  const approvedDrawings = previouslyApprovedDrawings(attachmentEvents);
  const unattended = unattendedDrawings(attachmentEvents);
  const step = attachment?.kind === "step";
  const requestSent = attachmentEvents.some(({ event }) => {
    const message = custom(event, "chat.message");
    return message && (message.artifact_id === attachment?.artifact_id || message.artifact_id === undefined);
  });
  const resultIsForAttachment = (value: { source_id?: string } | null) =>
    Boolean(value?.source_id && value.source_id === attachment?.artifact_id);
  const showAdvanced = !step || requestSent || attachmentEvents.some(({ event }) => {
    const value = custom(event, "drawing.ready");
    return resultIsForAttachment(value) && approvedDrawings.has(value.revision_id);
  });
  const [mesh, setMesh] = useState<{ id: string; data: MeshData } | null>(null);
  const [error, setError] = useState(false);
  const [comparisonOpen, setComparisonOpen] = useState(false);
  const [drawingOpen, setDrawingOpen] = useState(false);
  const [variantOpen, setVariantOpen] = useState(false);
  const [playingOriginal, setPlayingOriginal] = useState(false);
  const [refreshingOriginal, setRefreshingOriginal] = useState(false);
  const [refreshJob, setRefreshJob] = useState<string>();
  const [refreshError, setRefreshError] = useState<string>();
  const [showScenarios, setShowScenarios] = useState(false);
  const [editingGrasp, setEditingGrasp] = useState<string | null>(null);

  const sketch = events.map(({ event }) => custom(event, "sketch.ready"))
    .reverse().find((value) => value?.source_id && value.source_id === attachment?.artifact_id) as Sketch | undefined;
  const reconstruction = (showAdvanced ? [...attachmentEvents].reverse().map(({ event }) => custom(event, "cad.reconstructed"))
    .find((value) => resultIsForAttachment(value) && !unattended.has(value.revision_id)) : undefined) as Reconstruction | undefined;
  const original = showAdvanced ? [...attachmentEvents].reverse().map(({ event }) => custom(event, "trajectory.ready"))
    .find(resultIsForAttachment) : undefined;
  const refreshFailure = refreshError || (refreshJob && [...events].reverse().find(({ event }) =>
    (event.metadata as { jobId?: string } | undefined)?.jobId === refreshJob && event.type === "RUN_ERROR")
    ? copy.actionError : undefined);

  async function toggleOriginal() {
    if (!original) return;
    if (playingOriginal) {
      setPlayingOriginal(false);
      return;
    }
    setPlayingOriginal(true);
    if (original.motion_policy || (refreshJob && !refreshFailure) || refreshingOriginal) return;
    setRefreshError(undefined);
    setRefreshingOriginal(true);
    try {
      const result = await command(session, "refresh_reference", { artifact_id: original.artifact_id }, revision);
      setRefreshJob(result.job_id);
    } catch {
      setRefreshError(copy.actionError);
    } finally {
      setRefreshingOriginal(false);
    }
  }

  const binding = (showAdvanced ? [...attachmentEvents].reverse().map(({ event }) => custom(event, "simulation.binding"))
    .find(resultIsForAttachment) : undefined) as GraspBinding | undefined;
  const confirmed = [...events].reverse().map(({ event }) => custom(event, "simulation.binding.confirmed"))
    .find((value) => value?.mesh_id === binding?.artifact_id) as ConfirmedGrasp | undefined;
  const draftGrasp = Boolean(binding && (!original || editingGrasp === original.artifact_id));
  const drawingSource = sketch?.artifact_id ?? attachment?.artifact_id;
  const originalDrawing = events.map(({ event }) => custom(event, "drawing.ready"))
    .reverse().find((value) => value?.source_id && value.source_id === drawingSource &&
      !unattended.has(value.revision_id)) as Drawing | undefined;
  const variant = attachmentEvents.map(({ event }) => custom(event, "variant.ready"))
    .reverse().find((value) => value && (value.revision_id === revision ||
      value.parent_revision === revision)) as
    (Drawing & { label: string; before_mm: number; after_mm: number }) | undefined;
  const drawing = variant ?? originalDrawing;
  const displayDrawing = drawing && [...events].reverse().map(({ event }) => custom(event, "drawing.sheet_ready"))
    .find((value) => value?.original_id === drawing.drawing_id) as
    Pick<Drawing, "drawing_id" | "mapping_id"> | undefined;
  const automaticDrawingId = !variant && originalDrawing?.auto_open ? originalDrawing.drawing_id : undefined;
  useEffect(() => {
    if (!automaticDrawingId) return;
    setDrawingOpen(true);
    setPlayingOriginal(false);
    setComparisonOpen(false);
  }, [automaticDrawingId]);
  const program = [...attachmentEvents].reverse().map(({ event }) => custom(event, "candidate.ready"))
    .find((value) => value?.geometry_revision && value.geometry_revision === revision);
  const batch = [...events].reverse().map(({ event }) => custom(event, "simulation.completed"))
    .find((value) => value?.program_revision && value.program_revision === program?.revision_id) as Batch | undefined;
  const simulationProgress = [...events].reverse().map(({ event }) => custom(event, "simulation.progress"))
    .find((value) => value?.program_revision && value.program_revision === program?.revision_id);
  const meshId = draftGrasp && !drawingOpen && !comparisonOpen && !variantOpen && binding ? binding.artifact_id
    : variantOpen && variant ? variant.mesh_id : originalMeshId ?? originalDrawing?.mesh_id;
  useEffect(() => {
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

  const model = mesh?.id === meshId ? mesh?.data : null;
  return <section className="panel workspace" aria-label={copy.workspace}>
    <div className="actions">
      <h2>{copy.workspace}</h2>
      {program && <button aria-pressed={showScenarios} onClick={() => setShowScenarios(!showScenarios)}>
        {showScenarios ? copy.showSource : copy.scenarios}
      </button>}
    </div>
    {evidence ? <div>
      <button onClick={closeEvidence}>{copy.closeEvidence}</button>
      <Suspense fallback={<p>{copy.evidencePending}</p>}>
        <PointGraph key={JSON.stringify(evidence)} session={session} target={evidence} copy={copy} />
      </Suspense>
    </div> : showScenarios && program ? <ScenarioGrid key={batch?.batch_id ?? program.revision_id}
      copy={copy} session={session} batch={batch} progress={simulationProgress} />
      : attachment ? <div className="artifact">
      <div className="artifact-header">
        <strong>{attachment.filename}</strong>
        <span>{variant && (variantOpen || drawingOpen) ? copy.variant : copy.original}</span>
        {step && model && !showAdvanced && <span>{copy.stepPreviewOnly}</span>}
        {step && !originalDrawing && drawingJob && ["CUSTOM", "RUN_STARTED"].includes(drawingJob.type) &&
          <span role="status">{copy.preparingDrawing}</span>}
        {original && <button onClick={() => void toggleOriginal()}>
          {playingOriginal ? copy.showSource : copy.playOriginal}
        </button>}
        {confirmed && original?.binding_id === confirmed.artifact_id && !draftGrasp &&
          <span role="status">{copy.graspConfirmed}</span>}
        {binding && original && !draftGrasp && <button onClick={() => {
          setPlayingOriginal(false);
          setDrawingOpen(false);
          setComparisonOpen(false);
          setVariantOpen(false);
          setEditingGrasp(original.artifact_id);
        }}>{copy.editGraspFaces}</button>}
        {variant && <button onClick={() => {
          setVariantOpen(!variantOpen);
          setDrawingOpen(false);
          setPlayingOriginal(false);
          setComparisonOpen(false);
        }}>{variantOpen ? copy.showSource : copy.showVariant}</button>}
        {drawing && <button onClick={() => {
          setDrawingOpen(!drawingOpen);
          setPlayingOriginal(false);
          setComparisonOpen(false);
        }}>
          {drawingOpen ? copy.showSource : copy.showDrawing}
        </button>}
        {reconstruction?.original_mesh && <button onClick={() => setComparisonOpen(!comparisonOpen)}>
          {comparisonOpen ? copy.closeComparison : copy.compare}
        </button>}
      </div>
      {playingOriginal && original ? original.motion_policy
        ? <Suspense fallback={<p>{copy.connect}</p>}>
          <RobotPlayback key={original.artifact_id} session={session} artifactId={original.artifact_id} copy={copy} />
        </Suspense>
        : refreshFailure ? <p role="alert">{refreshFailure}</p> : <p role="status">{copy.preparingSimulation}</p>
      : drawingOpen && drawing ? <>
          {variant && <p>{dimensionLabel(variant.label)} · {variant.before_mm} → {variant.after_mm} mm</p>}
          <DrawingView key={drawing.revision_id} drawing={drawing} display={displayDrawing} session={session} copy={copy}
            onSelect={(dimension) => onDimension(drawing, dimension)} />
        </>
        : comparisonOpen && reconstruction ? <Comparison key={reconstruction.revision_id} session={session} result={reconstruction} copy={copy} />
        : model ? <Suspense fallback={<div className="canvas">{copy.preparingMesh}</div>}>
          {draftGrasp && binding && meshId === binding.artifact_id
            ? <GraspReview key={`${binding.artifact_id}:${binding.proposals ? "ready" : "legacy"}`}
              binding={binding} confirmed={confirmed} model={model} copy={copy} session={session}
              revision={revision} events={events} />
            : <PartViewer data={model} copy={copy} />}
        </Suspense>
        : sketch ? <SketchOverlay sketch={sketch} session={session} fieldId={sketchFocus} copy={copy} />
        : <div className="canvas">
          {attachment.kind !== "step"
            ? <img src={artifactUrl(session, attachment.artifact_id)} alt={attachment.filename} />
            : <p>{error ? copy.viewerError : preview?.type === "RUN_ERROR" ? copy.stepError : copy.preparingMesh}</p>}
        </div>}
    </div> : <div className="canvas"><p>{copy.empty}</p></div>}
  </section>;
}
