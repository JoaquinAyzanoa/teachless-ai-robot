import { useState } from "react";
import type { Copy } from "../i18n/text";

export type Review = {
  review_id: string; revision_id: string; artifact_ids: string[]; kind: string;
  decision?: string;
  source_id?: string;
};

const statuses = { accept: "accepted", reject: "rejected", comment: "commented" } as const;

export function reviewIsPending(review: Review) {
  return !review.decision || review.decision === "comment";
}

export function ReviewCard({ review, copy, decide, nextStep, finishEditing = false, disabled = false }: {
  review: Review; copy: Copy; nextStep?: string; finishEditing?: boolean; disabled?: boolean;
  decide: (review: Review, decision: string, comment: string) => Promise<void>;
}) {
  const [comment, setComment] = useState("");
  const [showComment, setShowComment] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(false);
  const label = review.kind === "variant_drawing" ? copy.variantDrawing : copy.originalDrawing;
  const status = review.decision && statuses[review.decision as keyof typeof statuses];
  const pending = reviewIsPending(review);
  const statusTone = status === "accepted" ? "p-ok" : status === "rejected" ? "p-bad" : "p-warn";
  const waiting = sending || disabled;

  async function submit(decision: string) {
    setSending(true);
    setError(false);
    try {
      await decide(review, decision, comment);
      if (decision === "comment") {
        setComment("");
        setShowComment(false);
      }
      if (decision !== "finish") setSending(false);
    } catch {
      setError(true);
      setSending(false);
    }
  }

  return <section className="review" data-decision={review.decision} aria-label={finishEditing ? copy.finishEditingQuestion : undefined}>
    <div className="review-heading">
      <svg className="review-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M5 4h14v16H5zM8 16l7-7m-6 2 4 4m-2-6 1 1m1-3 1 1m1-3 2 2" />
      </svg>
      <strong>{label}</strong>
      <span className={`review-status pill ${statusTone}`}>{status ? copy[status] : finishEditing ? copy.draftSaved : copy.pending}</span>
    </div>
    {nextStep && <p className="review-next-step">{nextStep}</p>}
    {pending && <>
      {showComment && <label className="review-comment">{copy.observation}
        <textarea value={comment} onChange={(event) => setComment(event.target.value)} />
      </label>}
      <div className="actions review-actions">
        <button type="button" className="btn navy" disabled={waiting} onClick={() => void submit(finishEditing ? "finish" : "accept")}>
          {finishEditing ? copy.finishEditing : copy.accept}
        </button>
        <button className="btn" type="button" disabled={waiting} onClick={() => void submit("reject")}>{copy.reject}</button>
        {showComment && <button className="btn" type="button" disabled={waiting || !comment.trim()} onClick={() => void submit("comment")}>{copy.comment}</button>}
        <button type="button" className="btn review-comment-toggle" aria-expanded={showComment} onClick={() => setShowComment(!showComment)}>
          {showComment ? copy.hideComment : copy.addComment}
        </button>
      </div>
    </>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
