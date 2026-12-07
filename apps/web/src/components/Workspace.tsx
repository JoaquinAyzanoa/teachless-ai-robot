import { lazy, Suspense, useEffect, useState } from "react";
import { artifactUrl, command, type Attachment, type Locale, type SessionEvent } from "../api/session";
import { dimensionLabel, validationInterruption } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { custom, previouslyApprovedDrawings, unattendedDrawings } from "../state/sessionReducer";
import { SketchOverlay, type Sketch } from "../sketch/SketchOverlay";
import { OriginalPlayback, ScenarioGrid } from "../simulation/ScenarioGrid";
import type { Result, validationHistory } from "../simulation/validation";
import type { EvidenceTarget } from "../evidence/PointGraph";
import { DrawingView, type MarkedDrawing, type Drawing, type VariantDrawing } from "../drawing/DrawingView";
import { Comparison, type Reconstruction } from "../viewer/Comparison";
import type { MeshData } from "../viewer/mesh";
import { TraceIcon } from "./ChatActivity";

const PointGraph = lazy(() => import("../evidence/PointGraph").then(({ PointGraph }) => ({ default: PointGraph })));
const PartViewer = lazy(() => import("../viewer/PartViewer").then(({ PartViewer }) => ({ default: PartViewer })));

function latestJobEvent(events: SessionEvent[], operation: string, artifactId: string | undefined) {
  const queued = [...events].reverse().find(({ event }) => {
    const job = custom(event, "job.queued");
    return job?.operation === operation && job.artifact_id === artifactId;
  });
  const id = (queued?.event.metadata as { jobId?: string } | undefined)?.jobId;
  return id ? [...events].reverse().find(({ event }) =>
    (event.metadata as { jobId?: string } | undefined)?.jobId === id &&
    (["RUN_STARTED", "RUN_ERROR", "RUN_FINISHED"].includes(event.type) ||
      custom(event, "job.cancel")?.state === "cancelled"))?.event ?? queued?.event : undefined;
}

export function Workspace({ copy, locale, session, attachment, events, sketchFocus, revision, variant, marked, onMark, evidence, closeEvidence,
  validation, cellVersion, selectedBatch, inspectSimulation, attachSource }: {
  copy: Copy; locale: Locale; session: string; attachment: Attachment | null; events: SessionEvent[]; sketchFocus: string | null; revision: string | null;
  evidence: EvidenceTarget | null; closeEvidence: () => void; variant?: VariantDrawing;
  marked: MarkedDrawing | null; onMark: (drawing: MarkedDrawing) => void;
  validation: ReturnType<typeof validationHistory>; cellVersion?: string; selectedBatch?: string;
  inspectSimulation: (id?: string) => void;
  attachSource: () => void;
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
  const [draftRevision, setDraftRevision] = useState<string>();
  const [playingOriginal, setPlayingOriginal] = useState(false);
  const [refreshingOriginal, setRefreshingOriginal] = useState(false);
  const [refreshJob, setRefreshJob] = useState<string>();
  const [refreshError, setRefreshError] = useState<string>();
  const [showScenarios, setShowScenarios] = useState(false);

  const sketch = events.map(({ event }) => custom(event, "sketch.ready"))
    .reverse().find((value) => value?.source_id && value.source_id === attachment?.artifact_id) as Sketch | undefined;
  const drawingSource = sketch?.artifact_id ?? attachment?.artifact_id;
  const reconstructionSource = sketch?.clarifies ?? drawingSource;
  const reconstruction = (showAdvanced ? [...attachmentEvents].reverse().map(({ event }) => custom(event, "cad.reconstructed"))
    .find((value) => value && value.source_id === reconstructionSource && !unattended.has(value.revision_id)) : undefined) as Reconstruction | undefined;
  const unverifiedSketch = !step && reconstruction?.passed === false && reconstruction.mesh ? reconstruction : undefined;
  const draftOpen = unverifiedSketch != null && unverifiedSketch.revision_id === draftRevision;
  const originalDrawing = events.map(({ event }) => custom(event, "drawing.ready"))
    .reverse().find((value) => value?.source_id && value.source_id === drawingSource &&
      !unattended.has(value.revision_id)) as Drawing | undefined;
  const reference = showAdvanced ? [...attachmentEvents].reverse().map(({ event }) => custom(event, "reference.simulated"))
    .find((value) => resultIsForAttachment(value) &&
      (step || value.revision_id === originalDrawing?.revision_id)) as { results: Result[] } | undefined : undefined;
  const originalResult = reference?.results.find((result) => result.status === "passed") ?? reference?.results[0];
  const referenceJob = step
    ? latestJobEvent(events, "prepare_step_simulation", attachment?.artifact_id)
    : originalDrawing && latestJobEvent(events, "simulate_reference", originalDrawing.mesh_id);
  const referenceRunning = referenceJob?.type === "RUN_STARTED" || referenceJob?.type === "CUSTOM";
  const refreshFailure = refreshError || (refreshJob && [...events].reverse().find(({ event }) =>
    (event.metadata as { jobId?: string } | undefined)?.jobId === refreshJob && event.type === "RUN_ERROR"));

  async function toggleOriginal() {
    if (!attachment) return;
    if (playingOriginal) {
      setPlayingOriginal(false);
      return;
    }
    setPlayingOriginal(true);
    setDrawingOpen(false);
    setComparisonOpen(false);
    setVariantOpen(false);
    if (reference || referenceRunning || (refreshJob && !refreshFailure) || refreshingOriginal) return;
    setRefreshError(undefined);
    setRefreshingOriginal(true);
    try {
      const result = await command(session, "refresh_reference", { artifact_id: attachment.artifact_id }, revision);
      setRefreshJob(result.job_id);
    } catch {
      setRefreshError(copy.actionError);
    } finally {
      setRefreshingOriginal(false);
    }
  }

  const drawing = variant ?? originalDrawing;
  const displayDrawing = drawing && [...events].reverse().map(({ event }) => custom(event, "drawing.sheet_ready"))
    .find((value) => value?.original_id === drawing.drawing_id) as
    Pick<Drawing, "drawing_id" | "mapping_id"> | undefined;
  const draftDrawingId = variant?.revision_id !== revision ? variant?.drawing_id : undefined;
  const automaticDrawingId = draftDrawingId ?? (!variant && originalDrawing && (originalDrawing.auto_open || !step)
    ? originalDrawing.drawing_id : undefined);
  const clarificationId = sketch?.clarifies && sketch.artifact_id;
  useEffect(() => {
    if (clarificationId) setDraftRevision(undefined);
  }, [clarificationId]);
  useEffect(() => {
    if (!automaticDrawingId) return;
    setDrawingOpen(true);
    setComparisonOpen(false);
    if (draftDrawingId) {
      setPlayingOriginal(false);
      setVariantOpen(false);
      setDraftRevision(undefined);
    }
  }, [automaticDrawingId, draftDrawingId]);
  const candidateEvent = [...attachmentEvents].reverse().find(({ event }) =>
    custom(event, "candidate.ready")?.geometry_revision === revision || custom(event, "candidate.pending")?.revision_id === revision);
  const program = candidateEvent && custom(candidateEvent.event, "candidate.ready");
  const currentRun = [...validation.runs].reverse().find(({ batch }) => batch.program_revision === program?.revision_id);
  const run = selectedBatch ? validation.byId.get(selectedBatch) : currentRun;
  const isCurrentRun = run !== undefined && run === currentRun;
  const interruptedValidation = program && validationInterruption(latestJobEvent(events, "validate_batch", program.artifact_id), copy);
  const oldLayout = !!(cellVersion && run?.batch.cell_version && run.batch.cell_version !== cellVersion);
  const scenariosVisible = !!selectedBatch || (showScenarios && !!program);
  const simulationProgress = [...events].reverse().map(({ event }) => custom(event, "simulation.progress"))
    .find((value) => value?.program_revision && value.program_revision === program?.revision_id);
  const canPlayOriginal = showAdvanced && (step || (originalDrawing && approvedDrawings.has(originalDrawing.revision_id)));
  const meshId = draftOpen ? unverifiedSketch.mesh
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
  return <section id="workspace-pane" className="platform workspace" aria-label={copy.workspace}>
    <header className="workspace-header">
      <div className="workspace-heading">
        <span className="panel-icon"><TraceIcon name="cad" size={18} /></span>
        <h2>{copy.workspace}</h2>
      </div>
      <div className="actions workspace-actions">
        {(program || scenariosVisible) && <button className="btn sm" aria-pressed={scenariosVisible} onClick={() => {
          inspectSimulation();
          setShowScenarios(!scenariosVisible);
        }}>
          {scenariosVisible ? copy.showSource : copy.scenarios}
        </button>}
        {attachment && !evidence && !scenariosVisible && <>
          {canPlayOriginal && <button className="btn sm" onClick={() => void toggleOriginal()}>
            {playingOriginal ? copy.showSource : copy.playOriginal}
          </button>}
          {variant && <button className="btn sm" onClick={() => {
            setVariantOpen(!variantOpen);
            setDraftRevision(undefined);
            setDrawingOpen(false);
            setPlayingOriginal(false);
            setComparisonOpen(false);
          }}>{variantOpen ? copy.showSource : copy.showVariant}</button>}
          {drawing && <button className="btn sm" onClick={() => {
            setDraftRevision(undefined);
            setDrawingOpen(playingOriginal || !drawingOpen);
            setPlayingOriginal(false);
            setComparisonOpen(false);
          }}>
            {drawingOpen && !playingOriginal ? copy.showSource : copy.showDrawing}
          </button>}
          {reconstruction?.original_mesh && <button className="btn sm" onClick={() => setComparisonOpen(!comparisonOpen)}>
            {comparisonOpen ? copy.closeComparison : copy.compare}
          </button>}
          {unverifiedSketch && <button className="btn sm" aria-pressed={draftOpen} onClick={() => {
            setDraftRevision(draftOpen ? undefined : unverifiedSketch.revision_id);
            setDrawingOpen(false);
            setVariantOpen(false);
          }}>{draftOpen ? copy.showSketch : copy.viewDraftSolid}</button>}
        </>}
      </div>
    </header>
    {evidence ? <div>
      <button className="btn sm" onClick={closeEvidence}>{copy.closeEvidence}</button>
      <Suspense fallback={<p>{copy.evidencePending}</p>}>
        <PointGraph key={JSON.stringify(evidence)} session={session} target={evidence} copy={copy} />
      </Suspense>
    </div> : scenariosVisible ? <div className="simulation-grid">
      {validation.runs.length > 1 && <label className="simulation-run-selector">{copy.validationRun}
        <select aria-label={copy.validationRun} value={selectedBatch ?? ""} onChange={(event) => {
          setShowScenarios(true);
          inspectSimulation(event.target.value || undefined);
        }}>
          <option value="">{copy.currentRun}{currentRun && ` · ${currentRun.number}`}</option>
          {validation.runs.map(({ number, batch }) => <option key={batch.batch_id} value={batch.batch_id}>
            {copy.validationRun} {number}
          </option>)}
        </select>
      </label>}
      <ScenarioGrid key={run?.batch.batch_id ?? program?.revision_id} copy={copy} locale={locale} session={session}
        run={run} progress={simulationProgress} interruption={interruptedValidation} historical={!!run && !isCurrentRun}
        gripAdviceJob={run && latestJobEvent(events, "propose_grip_adjustment", run.batch.artifact_id)}
        canRevalidate={isCurrentRun && oldLayout} canCorrect={isCurrentRun && !oldLayout}
        onRerun={() => { setShowScenarios(true); inspectSimulation(); }}
        decision={run && validation.latestDecision.get(run.batch.batch_id)} events={events} />
    </div>
      : attachment ? <div className="artifact">
      <div className="artifact-header">
        <span>{draftOpen ? copy.unverifiedSolid : variant && (variantOpen || drawingOpen) ? copy.variant : copy.original}</span>
        {step && model && !showAdvanced && <span>{copy.stepPreviewOnly}</span>}
        {step && !originalDrawing && drawingJob && ["CUSTOM", "RUN_STARTED"].includes(drawingJob.type) &&
          <span role="status">{copy.preparingDrawing}</span>}
      </div>
      {playingOriginal ? originalResult
        ? <OriginalPlayback copy={copy} session={session} result={originalResult} locale={locale} />
        : refreshFailure ? <p role="alert">{copy.actionError}</p>
          : <p role="status">{copy.preparingSimulation}</p>
      : drawingOpen && drawing ? <>
          {variant && <p>{dimensionLabel(variant.label)} · {variant.before_mm} → {variant.after_mm} mm</p>}
          {variant?.dependent_dimension && <p>
            {variant.dependent_dimension.parameter_id === "depth" ? copy.pocketDepth : copy.pocketFloorThickness} ·{" "}
            {variant.dependent_dimension.before_mm} → {variant.dependent_dimension.after_mm} mm
          </p>}
          <DrawingView key={drawing.revision_id} drawing={drawing} display={displayDrawing} session={session} copy={copy}
            mark={marked?.drawing.drawing_id === drawing.drawing_id ? marked.mark : undefined}
            onMark={(mark) => onMark({ drawing: { ...drawing, mapping_id: displayDrawing?.mapping_id ?? drawing.mapping_id }, mark })} />
        </>
        : comparisonOpen && reconstruction ? <Comparison key={reconstruction.revision_id} session={session} result={reconstruction} copy={copy} />
        : model ? <Suspense fallback={<div className="canvas">{copy.preparingMesh}</div>}>
          <PartViewer data={model} copy={copy} />
        </Suspense>
        : draftOpen ? <p role={error ? "alert" : "status"}>{error ? copy.viewerError : copy.preparingMesh}</p>
        : sketch ? <SketchOverlay sketch={sketch} session={session} fieldId={sketchFocus} copy={copy} />
        : <div className="canvas">
          {attachment.kind !== "step"
            ? <img src={artifactUrl(session, attachment.artifact_id)} alt={attachment.filename} />
            : <p>{error ? copy.viewerError : preview?.type === "RUN_ERROR" ? copy.stepError : copy.preparingMesh}</p>}
        </div>}
    </div> : <div className="empty workspace-empty">
      <div>
        <span className="workspace-empty-icon"><TraceIcon name="cad" size={26} /></span>
        <h3>{copy.emptyTitle}</h3>
        <p>{copy.empty}</p>
        <button className="btn navy" type="button" onClick={attachSource}>{copy.attach}</button>
      </div>
    </div>}
  </section>;
}
