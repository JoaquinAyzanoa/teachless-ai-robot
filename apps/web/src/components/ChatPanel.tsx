import { useRef, useState, type DragEvent } from "react";
import type { BaseEvent } from "@ag-ui/core";
import { command, request, type Attachment, type Locale, type SessionEvent } from "../api/session";
import type { Copy } from "../i18n/text";
import { custom } from "../state/sessionReducer";
import type { Dimension, Drawing } from "../drawing/DrawingView";
import type { EvidenceTarget } from "../evidence/PointGraph";
import { CandidateView, PendingRules, type Candidate, type Pending } from "../rules/Candidate";
import { ReleasePanel, type Release } from "../release/ReleasePanel";
import { RuleReview, type RuleProposal } from "../rules/RuleReview";
import { MissingMeasures } from "../sketch/MissingMeasures";
import type { Sketch } from "../sketch/SketchOverlay";
import { ReviewCard, type Review } from "./ReviewCard";

function jobInfo(events: SessionEvent[]) {
  const jobs = new Map<string, BaseEvent>();
  for (const { event } of events) {
    const id = (event.metadata as { jobId?: unknown } | undefined)?.jobId;
    if (typeof id !== "string") continue;
    if (event.type === "RUN_STARTED" || event.type === "RUN_FINISHED" || event.type === "RUN_ERROR") {
      jobs.set(id, event);
    }
  }
  return jobs;
}

export function ChatPanel({ copy, session, events, revision, attachment, onSketchFocus, selected, onEvidence, locale }: {
  copy: Copy; session: string; events: SessionEvent[]; revision: string | null; attachment: Attachment | null;
  onSketchFocus: (field: string) => void;
  locale: Locale;
  onEvidence: (target: EvidenceTarget) => void;
  selected: { dimension: Dimension; drawing: Drawing } | null;
}) {
  const dragDepth = useRef(0);
  const [draggingFile, setDraggingFile] = useState(false);
  const [draft, setDraft] = useState("");
  const [reference, setReference] = useState<{ dimension: string; value: string } | null>(null);
  const options = selected?.dimension.reference_options ?? [];
  const selectedReference = options.length === 1 ? options[0]
    : reference?.dimension === selected?.dimension.dimension_id ? reference?.value : undefined;
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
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
  const jobs = jobInfo(events);
  const candidateEvent = [...events].reverse().find(({ event }) =>
    custom(event, "candidate.ready")?.geometry_revision === revision
    || custom(event, "candidate.pending")?.revision_id === revision);
  const candidate = candidateEvent && custom(candidateEvent.event, "candidate.ready") as Candidate | undefined;
  const release = [...events].reverse().map(({ event }) => custom(event, "release.ready"))
    .find((value) => value?.candidate_revision && value.candidate_revision === candidate?.revision_id) as Release | undefined;
  const releaseDecision = [...events].reverse().map(({ event }) => custom(event, "release.decided"))
    .find((value) => value?.release_id && value.release_id === release?.review_id)?.decision;
  const pending = candidateEvent && custom(candidateEvent.event, "candidate.pending") as Pending | undefined;
  const ruleProposal = [...events].reverse().map(({ event }) => custom(event, "rules.proposed"))
    .find((value) => value?.variant_revision === revision) as RuleProposal | undefined;
  const reviewedRules = new Set(events.map(({ event }) => custom(event, "rules.reviewed")?.review_id));
  const sketches = events.map(({ event }) => custom(event, "sketch.ready"))
    .filter((value): value is Sketch => value !== null && value.missing.length > 0);
  const answered = new Set(events.map(({ event }) => custom(event, "sketch.answered")?.review_id));

  async function invoke(kind: string, payload: object) {
    setError(null);
    try {
      await command(session, kind, payload, revision);
    } catch {
      setError(copy.actionError);
    }
  }

  async function send() {
    if (!draft.trim() || sending || (selected && !selectedReference)) return;
    setSending(true);
    setError(null);
    try {
      const kind = selected ? "edit_parameter" : "chat";
      const payload = selected ? {
        message: draft.trim(), mapping_id: selected.drawing.mapping_id,
        dimension_id: selected.dimension.dimension_id, reference: selectedReference,
      } : { message: draft.trim(), artifact_id: attachment?.artifact_id };
      const key = JSON.stringify([payload, revision]);
      if (pendingCommand.current?.key !== key) {
        pendingCommand.current = { key, id: crypto.randomUUID() };
      }
      await command(session, kind, payload, revision, pendingCommand.current.id);
      pendingCommand.current = null;
      setDraft("");
    } catch {
      setError(copy.actionError);
    } finally {
      setSending(false);
    }
  }

  async function upload(file?: File) {
    if (!file) return;
    setError(null);
    const form = new FormData();
    form.append("file", file);
    try {
      await request(`/sessions/${session}/uploads`, { method: "POST", body: form });
    } catch {
      setError(copy.uploadError);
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

  return <section className="panel chat" aria-label={copy.chat}
    onDragEnter={enterFileDrag} onDragOver={allowFileDrop} onDragLeave={leaveFileDrag} onDrop={dropFile}>
    {draggingFile && <div className="attachment-drop" role="status">{copy.dropAttachment}</div>}
    <h2>{copy.chat}</h2>
    <div className="messages" role="log">
      <p className="message">{copy.welcome}</p>
      {events.map(({ seq, event }) => {
        const user = custom(event, "chat.message"), response = custom(event, "chat.reply");
        const tool = custom(event, "tool.status"), progress = custom(event, "job.progress");
        const cadAttempt = custom(event, "cad.attempt");
        if (user || response) return <p className={`message ${user ? "user" : ""}`} key={seq}>{(user ?? response).text}</p>;
        const recalled = custom(event, "memory.consulted");
        if (recalled) return <div className="actions" key={seq}>
          {(recalled.memory_ids as string[]).map((id, i) => <button key={id}
            onClick={() => onEvidence({ kind: "memory", memory: id })}>{copy.openSource} {i + 1}</button>)}
        </div>;
        const replay = custom(event, "release.replaying");
        if (replay && replay.finished === 8) return <p className="progress" key={seq}>{copy.replaying} · 8/8</p>;
        if (custom(event, "rules.analyzing")) return <p className="progress" key={seq}>{copy.analyzeRules}</p>;
        if (tool || cadAttempt) return <details className="progress" key={seq}>
          <summary>{tool ? `${copy.operation} · ${tool.name}` : `${copy.cadAttempt} ${cadAttempt.attempt}`}</summary>
          <p>{tool
            ? tool.status === "completed" ? copy.complete : copy.failure
            : cadAttempt.status === "passed" ? copy.complete : copy.pending}</p>
          {cadAttempt?.diagnostic && <pre>{JSON.stringify(cadAttempt.diagnostic, null, 2)}</pre>}
        </details>;
        if (progress) return <p className="progress" key={seq}>{progress.message}</p>;
        return null;
      })}
      {sketches.map((sketch) => <MissingMeasures key={sketch.review_id} sketch={sketch}
        copy={copy} session={session} revision={revision} answered={answered.has(sketch.review_id)}
        focus={onSketchFocus} />)}
      {release && <ReleasePanel key={release.review_id} release={release} decision={releaseDecision}
        copy={copy} locale={locale} session={session} />}
      {candidate && <CandidateView copy={copy} candidate={candidate}
        select={(point) => onEvidence({ kind: "point", candidate: candidate.revision_id, point: point.point_id })} />}
      {pending && <PendingRules key={pending.rule_set_id} copy={copy} session={session} value={pending} />}
      {ruleProposal && <RuleReview key={ruleProposal.review_id} proposal={ruleProposal} copy={copy}
        session={session} reviewed={reviewedRules.has(ruleProposal.review_id)} />}
      {[...reviews.values()].filter((review) =>
        review.decision || !review.source_id || review.source_id === attachment?.artifact_id
      ).map((review) => <ReviewCard key={review.review_id} review={review} copy={copy}
        decide={async (review, decision, comment) => {
          await command(session, "review", { review_id: review.review_id, revision_id: review.revision_id,
            decision, comment: comment || null }, review.revision_id);
        }} />)}
      {[...jobs].map(([jobId, event]) => <div className="job" data-job-id={jobId} key={jobId}>
        {event.type === "RUN_STARTED" && <><span>{copy.working}</span><button onClick={() => void invoke("cancel", { job_id: jobId })}>{copy.cancel}</button></>}
        {event.type === "RUN_FINISHED" && <span>{copy.complete}</span>}
        {event.type === "RUN_ERROR" && <><span>{(event as BaseEvent & { code?: string }).code === "cancelled" ? copy.cancelled : copy.failure}</span>
          {(event as BaseEvent & { code?: string }).code !== "cancelled" &&
            <span>{(event as BaseEvent & { message?: string }).message}</span>}
          {(event as BaseEvent & { code?: string }).code === "failed" && <button onClick={() => void invoke("retry", { job_id: jobId })}>{copy.retry}</button>}</>}
      </div>)}
    </div>
    <form className="compose" onSubmit={(event) => { event.preventDefault(); void send(); }}>
      <textarea aria-label={copy.placeholder} placeholder={copy.placeholder} value={draft} onChange={(event) => setDraft(event.target.value)} />
      {selected && <div className="card">
        <strong>{selected.dimension.label} · {selected.dimension.value_mm} mm</strong>
        {options.length > 1 && <label>{copy.fixedReference}
          <select value={selectedReference ?? ""} onChange={(event) => setReference({
            dimension: selected.dimension.dimension_id, value: event.target.value,
          })}>
            <option value="">{copy.select}</option>
            {options.map((option) => <option key={option} value={option}>
              {copy[option as "min" | "max" | "center" | "axis"]}
            </option>)}
          </select>
        </label>}
      </div>}
      {attachment && <span>{copy.attachment} · {attachment.filename}</span>}
      <div className="actions">
        <label className="fileButton" title={copy.attach}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M21.4 11.6l-9.2 9.2a5.5 5.5 0 0 1-7.8-7.8l9.9-9.9a3.7 3.7 0 0 1 5.2 5.2l-9.9 9.9a1.8 1.8 0 0 1-2.6-2.6l9.2-9.2" />
          </svg>
          <input type="file" aria-label={copy.attach} accept=".step,.stp,.png,.jpeg,.jpg,.webp" onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            void upload(file);
          }} />
        </label>
        <button className="primary" type="submit" disabled={!draft.trim() || sending || (!!selected && !selectedReference)}>{copy.send}</button>
      </div>
      {error && <p role="alert">{error}</p>}
    </form>
  </section>;
}
