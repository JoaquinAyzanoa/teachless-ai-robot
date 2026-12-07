import { Fragment, useLayoutEffect, useRef, useState, type DragEvent, type RefObject } from "react";
import { command, request, type Attachment, type Locale, type SessionEvent } from "../api/session";
import { dimensionLabel, displayExplanation } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { custom, unattendedDrawings } from "../state/sessionReducer";
import type { Dimension, MarkedDrawing } from "../drawing/DrawingView";
import type { EvidenceTarget } from "../evidence/PointGraph";
import { CandidateView, PendingRules, type Candidate, type Pending } from "../rules/Candidate";
import { ReleasePanel, type Release } from "../release/ReleasePanel";
import { RuleReview, type RuleProposal } from "../rules/RuleReview";
import { MissingMeasures } from "../sketch/MissingMeasures";
import type { Sketch } from "../sketch/SketchOverlay";
import { ValidationActivity, correctionMessage } from "../simulation/ValidationActivity";
import type { validationHistory } from "../simulation/validation";
import { ReviewCard, reviewIsPending, type Review } from "./ReviewCard";
import { EditingReview } from "./EditingReview";

import { ChatActivity, TraceIcon } from "./ChatActivity";
import { actorLabels, chatActivity } from "../state/executionTrace";

function Message({ text, user, copy, cad, recommendationSource }: {
  text: string; user?: boolean; copy: Copy; cad?: boolean; recommendationSource?: string;
}) {
  const author = user ? copy.you : cad ? copy.cadAgent : copy.director;
  return <article className={`message ${user ? "user" : "assistant"}`} aria-label={author}>
    {!user && <span className="message-author-icon"><TraceIcon name={cad ? "cad" : "director"} size={17} /></span>}
    <div className="message-content">
      <span className="message-author">{author}</span>
      <p>{recommendationSource === "ai_general_knowledge" && <><b>{copy.aiRecommendation}</b> · </>}{text}</p>
    </div>
  </article>;
}

export function ChatPanel({ copy, session, events, revision, variantRevision, attachment, onSketchFocus, marked, onEvidence, locale,
  validation, inspectSimulation, onChooseDimension, onClearMark, sourceInput }: {
  copy: Copy; session: string; events: SessionEvent[]; revision: string | null; attachment: Attachment | null;
  variantRevision?: string;
  onSketchFocus: (field: string) => void;
  locale: Locale;
  onEvidence: (target: EvidenceTarget) => void;
  marked: MarkedDrawing | null;
  onChooseDimension: (dimension: Dimension) => void; onClearMark: () => void;
  validation: ReturnType<typeof validationHistory>; inspectSimulation: (id: string) => void;
  sourceInput: RefObject<HTMLInputElement | null>;
}) {
  const dragDepth = useRef(0);
  const transcript = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);
  useLayoutEffect(() => {
    if (followLatest.current && transcript.current) {
      transcript.current.scrollTop = transcript.current.scrollHeight;
    }
  }, [events]);
  const [draggingFile, setDraggingFile] = useState(false);
  const [draft, setDraft] = useState("");
  const [reference, setReference] = useState<{ dimension: string; value: string } | null>(null);
  const selected = marked?.mark.kind === "dimension" ? marked.mark.dimension : undefined;
  const ambiguous = marked?.mark.kind === "ambiguous" ? marked.mark.dimensions : undefined;
  const markLabel = selected ? `${dimensionLabel(selected.label)} · ${selected.value_mm} mm` : copy.markUnmatched;
  const dimensionKey = selected && `${marked?.drawing.mapping_id}:${selected.dimension_id}`;
  const options = selected?.reference_options ?? [];
  const selectedReference = options.length === 1 ? options[0]
    : reference?.dimension === dimensionKey ? reference?.value : undefined;
  const canEditDrawing = marked?.drawing.revision_id === (variantRevision ?? revision);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [receivedUpload, setReceivedUpload] = useState<string>();
  const pendingUpload = uploading || Boolean(receivedUpload && !events.some(({ event }) =>
    custom(event, "artifact.uploaded")?.artifact_id === receivedUpload));
  const pendingCommand = useRef<{ key: string; id: string } | null>(null);
  const reviews = new Map<string, Review>();
  for (const { event } of events) {
    const requested = custom(event, "review.requested") as Review | null;
    const decided = custom(event, "review.decided");
    if (requested) reviews.set(requested.review_id, { ...requested });
    if (decided && reviews.has(decided.review_id)) {
      reviews.get(decided.review_id)!.decision = decided.decision;
    }
  }
  const activities = chatActivity(events, copy);
  const live = [...activities.values()].reverse().find((activity) =>
    activity.state === "running" && activity.operation !== "preview_step");
  const unattended = unattendedDrawings(events);
  const currentAttachmentIndex = attachment ? events.findIndex(({ event }) =>
    custom(event, "artifact.uploaded")?.artifact_id === attachment.artifact_id) : -1;
  const attachmentEvents = events.slice(currentAttachmentIndex + 1);
  const editingJob = [...activities.values()].some((activity) => activity.operation === "edit_parameter" &&
    ["queued", "running", "cancelling"].includes(activity.state));
  const editPending = !!marked && (!selected || !canEditDrawing || editingJob || (options.length > 0 && !selectedReference));
  const variantIsDraft = !!variantRevision && variantRevision !== revision;
  const draftReview = variantIsDraft && [...reviews.values()].find((review) =>
    review.kind === "variant_drawing" && review.revision_id === variantRevision && reviewIsPending(review));
  const editingInProgress = editingJob || variantIsDraft;
  const editingChoice = [...attachmentEvents].reverse().find(({ event }) =>
    variantRevision && custom(event, "editing.decided")?.revision_id === variantRevision);
  const editingDecision = editingChoice && custom(editingChoice.event, "editing.decided")?.decision;
  const finishedAt = editingDecision === "finish" ? editingChoice?.seq : undefined;
  const candidateEvent = [...events].reverse().find(({ event }) =>
    custom(event, "candidate.ready")?.geometry_revision === revision
    || custom(event, "candidate.pending")?.revision_id === revision);
  const candidate = candidateEvent && custom(candidateEvent.event, "candidate.ready") as Candidate | undefined;
  const release = [...events].reverse().map(({ event }) => custom(event, "release.ready"))
    .find((value) => value?.candidate_revision && value.candidate_revision === candidate?.revision_id) as Release | undefined;
  const releaseDecision = [...events].reverse().map(({ event }) => custom(event, "release.decided"))
    .find((value) => value?.release_id && value.release_id === release?.review_id)?.decision;
  const pending = candidateEvent && custom(candidateEvent.event, "candidate.pending") as Pending | undefined;
  const ruleProposal = [...attachmentEvents].reverse().filter(({ seq }) => finishedAt === undefined || seq > finishedAt)
    .map(({ event }) => custom(event, "rules.proposed"))
    .find((value) => value?.variant_revision === revision) as RuleProposal | undefined;
  const reviewedRules = new Set(events.map(({ event }) => custom(event, "rules.reviewed")?.review_id));
  const rulesAlreadyReviewed = !!ruleProposal && reviewedRules.has(ruleProposal.review_id);
  const showEditingReview = variantRevision && finishedAt === undefined && (variantIsDraft || !rulesAlreadyReviewed);
  const editingReviewDisabled = editingJob || sending || pendingUpload;
  const activeSketch = [...attachmentEvents].reverse().map(({ event }) => custom(event, "sketch.ready"))
    .find((value) => value?.source_id === attachment?.artifact_id) as Sketch | undefined;
  const activeSketchDrawing = activeSketch && [...attachmentEvents].reverse()
    .map(({ event }) => custom(event, "drawing.ready"))
    .find((drawing) => drawing?.source_id === activeSketch.artifact_id);
  const sketchIds = new Set(events.flatMap(({ event }) => {
    const sketch = custom(event, "sketch.ready");
    return sketch ? [sketch.artifact_id] : [];
  }));
  const olderSketchDrawings = new Set(events.flatMap(({ event }) => {
    const drawing = custom(event, "drawing.ready");
    return drawing && drawing.source_id !== activeSketch?.artifact_id && sketchIds.has(drawing.source_id)
      ? [drawing.revision_id] : [];
  }));
  const answered = new Set(events.map(({ event }) => custom(event, "sketch.answered")?.review_id));
  const placeholder = activeSketch?.missing.length ? copy.sketchReplyPlaceholder : copy.placeholder;

  async function decideReview(review: Review, decision: string, comment: string) {
    if (decision === "finish") {
      await command(session, "editing_decision", { decision: "finish" }, review.revision_id);
      return;
    }
    await command(session, "review", { review_id: review.review_id, revision_id: review.revision_id,
      decision, comment: comment || null }, review.revision_id);
  }

  async function invoke(kind: string, payload: object) {
    setError(null);
    try {
      await command(session, kind, payload, revision);
    } catch {
      setError(copy.actionError);
    }
  }

  async function send() {
    if (!draft.trim() || sending || pendingUpload || editPending) return;
    setSending(true);
    setError(null);
    followLatest.current = true;
    try {
      const kind = selected ? "edit_parameter" : "chat";
      const payload = selected && marked ? {
        message: draft.trim(), mapping_id: marked.drawing.mapping_id,
        dimension_id: selected.dimension_id, reference: selectedReference,
      } : { message: draft.trim(), artifact_id: attachment?.artifact_id };
      const sourceRevision = selected && marked ? marked.drawing.revision_id : revision;
      const key = JSON.stringify([payload, sourceRevision]);
      if (pendingCommand.current?.key !== key) {
        pendingCommand.current = { key, id: crypto.randomUUID() };
      }
      await command(session, kind, payload, sourceRevision, pendingCommand.current.id);
      pendingCommand.current = null;
      setDraft("");
    } catch {
      setError(copy.actionError);
    } finally {
      setSending(false);
    }
  }

  async function upload(file?: File) {
    if (!file || uploading) return;
    setError(null);
    setUploading(true);
    followLatest.current = true;
    const form = new FormData();
    form.append("file", file);
    try {
      const saved = await request<Attachment>(`/sessions/${session}/uploads`, { method: "POST", body: form });
      setReceivedUpload(saved.artifact_id);
    } catch {
      setError(copy.uploadError);
    } finally {
      setUploading(false);
    }
  }

  function enterFileDrag(event: DragEvent) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    dragDepth.current += 1;
    setDraggingFile(true);
  }

  function allowFileDrop(event: DragEvent) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  }

  function leaveFileDrag() {
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (!dragDepth.current) setDraggingFile(false);
  }

  function dropFile(event: DragEvent) {
    const { files } = event.dataTransfer;
    if (!files.length) return;
    event.preventDefault();
    dragDepth.current = 0;
    setDraggingFile(false);
    if (files.length === 1) void upload(files[0]);
    else setError(copy.singleAttachment);
  }

  return <section id="chat-pane" className="platform chat" aria-label={copy.chat}
    onDragEnter={enterFileDrag} onDragOver={allowFileDrop} onDragLeave={leaveFileDrag} onDrop={dropFile}>
    {draggingFile && <div className="attachment-drop" role="status">{copy.dropAttachment}</div>}
    <header className="chat-header">
      <span className="panel-icon">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
          strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-1-2V7a2 2 0 0 1 2-2Zm3 5h8m-8 3h5" />
        </svg>
      </span>
      <h2>{copy.chat}</h2>
      <div className="chat-live" aria-live="polite">
        {live && <><span aria-hidden="true" />{copy[actorLabels[live.actor]]} · {copy.working}</>}
      </div>
    </header>
    <div className="messages" role="log" ref={transcript} onScroll={(event) => {
      const area = event.currentTarget;
      followLatest.current = area.scrollHeight - area.scrollTop - area.clientHeight < 72;
    }}>
      <Message text={copy.welcome} copy={copy} />
      {events.map(({ seq, event }) => {
        const run = validation.bySeq.get(seq);
        if (run) return <ValidationActivity key={seq} run={run} copy={copy} locale={locale}
          inspect={() => inspectSimulation(run.batch.batch_id)} />;
        const decision = validation.decisions.get(seq);
        if (decision) return <Message key={seq} text={correctionMessage(decision, copy)} user copy={copy} />;
        const user = custom(event, "chat.message"), response = custom(event, "chat.reply");
        const editing = custom(event, "editing.decided");
        const activity = activities.get(seq);
        const sketch = custom(event, "sketch.ready") as Sketch | null;
        if (sketch?.missing.length && sketch.source_id === attachment?.artifact_id &&
            (answered.has(sketch.review_id) || sketch.artifact_id === activeSketch?.artifact_id)) {
          return <MissingMeasures key={sketch.review_id} sketch={sketch}
            copy={copy} session={session} revision={revision} answered={answered.has(sketch.review_id)}
            focus={onSketchFocus} />;
        }
        if (user || response || editing || activity) return <Fragment key={seq}>
          {(user || response) && <Message text={user ? user.text : displayExplanation(response.text)}
            user={!!user} copy={copy} cad={response?.author === "cad"} recommendationSource={response?.recommendation_source} />}
          {editing && <Message text={editing.decision === "finish" ? copy.editingFinishedMessage : copy.editingContinuedMessage} user copy={copy} />}
          {activity && !(activity.operation === "validate_batch" && activity.state === "completed" && activity.progress) &&
            <ChatActivity activity={activity} copy={copy} locale={locale} session={session}
            invoke={(kind, payload) => void invoke(kind, payload)} />}
          {activity?.followUp && <Message text={activity.followUp} cad copy={copy} />}
        </Fragment>;
        const requested = custom(event, "review.requested");
        const review = requested && reviews.get(requested.review_id);
        if (review && (unattended.has(review.revision_id) ||
            (reviewIsPending(review) && (review.kind === "variant_drawing" || olderSketchDrawings.has(review.revision_id) ||
              (review.source_id && review.source_id !== attachment?.artifact_id))))) return null;
        return review ? <ReviewCard key={seq} review={review} copy={copy}
          nextStep={review.kind === "original_drawing" && review.decision === "accept" &&
            review.revision_id === revision && review.revision_id === activeSketchDrawing?.revision_id &&
            !editingInProgress ? copy.selectSketchEdit : undefined}
          decide={decideReview} /> : null;
      })}
      {release && !editingInProgress && <ReleasePanel key={release.review_id} release={release} decision={releaseDecision}
        copy={copy} locale={locale} session={session} />}
      {candidate && !editingInProgress && <CandidateView copy={copy} candidate={candidate}
        select={(point) => onEvidence({ kind: "point", candidate: candidate.revision_id, point: point.point_id })} />}
      {pending && !editingInProgress && <PendingRules key={pending.rule_set_id} copy={copy} session={session} value={pending}
        inspect={(candidate, point) => onEvidence({ kind: "point", candidate, point })} />}
      {ruleProposal && !editingInProgress && (finishedAt !== undefined || rulesAlreadyReviewed) && <RuleReview key={ruleProposal.review_id} proposal={ruleProposal} copy={copy}
        session={session} reviewed={reviewedRules.has(ruleProposal.review_id)} />}
    </div>
    {showEditingReview && (draftReview
      ? <ReviewCard key={draftReview.review_id} review={draftReview} copy={copy} decide={decideReview}
          nextStep={copy.editingQuestionDetail} finishEditing disabled={editingReviewDisabled} />
      : <EditingReview key={variantRevision} copy={copy} session={session} revision={variantRevision} disabled={editingReviewDisabled} />)}
    <form className="panel compose" onSubmit={(event) => { event.preventDefault(); void send(); }}>
      <textarea aria-label={placeholder} placeholder={placeholder} value={draft} onChange={(event) => setDraft(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            void send();
          }
        }} />
      {marked && <div className="drawing-mark">
        {ambiguous ? <select className="drawing-mark-options" aria-label={copy.markAmbiguous} value="" onChange={(event) => {
          const dimension = ambiguous.find((item) => item.dimension_id === event.target.value);
          if (dimension) onChooseDimension(dimension);
        }}>
          <option value="">{copy.markAmbiguous}</option>
          {ambiguous.map((dimension) => <option key={dimension.dimension_id} value={dimension.dimension_id}>
            {dimensionLabel(dimension.label)} · {dimension.value_mm} mm
          </option>)}
        </select> : <strong role="status" title={markLabel}>{markLabel}</strong>}
        {selected && !canEditDrawing && <span className="drawing-mark-note" title={copy.approveToEdit}>{copy.approveToEdit}</span>}
        {selected && canEditDrawing && dimensionKey && options.length > 1 &&
          <select aria-label={copy.fixedReference} title={copy.fixedReference}
            value={selectedReference ?? ""} onChange={(event) => setReference({
              dimension: dimensionKey, value: event.target.value,
            })}>
            <option value="">{copy.fixedReference}</option>
            {options.map((option) => <option key={option} value={option}>
              {copy[option as "min" | "max" | "center" | "axis"]}
            </option>)}
          </select>}
        <button className="btn drawing-mark-clear" type="button" aria-label={copy.clearMark} title={copy.clearMark}
          onClick={() => { setReference(null); onClearMark(); }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.75" strokeLinecap="round" aria-hidden="true">
            <path d="m6 6 12 12M18 6 6 18" />
          </svg>
        </button>
      </div>}
      <div className="compose-tools">
        <label className="fileButton" title={copy.attach}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M21.4 11.6l-9.2 9.2a5.5 5.5 0 0 1-7.8-7.8l9.9-9.9a3.7 3.7 0 0 1 5.2 5.2l-9.9 9.9a1.8 1.8 0 0 1-2.6-2.6l9.2-9.2" />
          </svg>
          <input ref={sourceInput} type="file" aria-label={copy.attach} disabled={uploading} accept=".step,.stp,.png,.jpeg,.jpg,.webp" onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            void upload(file);
          }} />
        </label>
        {attachment && <span className="attachment-chip" title={attachment.filename} aria-label={`${copy.attachment} · ${attachment.filename}`}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M6 3h8l4 4v14H6zM14 3v5h4" />
          </svg>
          <span>{attachment.filename}</span>
        </span>}
        <button className="btn navy send-button" type="submit" aria-label={copy.send} title={copy.send}
          disabled={!draft.trim() || sending || pendingUpload || editPending}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 19V5m-6 6 6-6 6 6" />
          </svg>
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
    </form>
  </section>;
}
