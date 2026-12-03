import { useState } from "react";
import type { Copy } from "../i18n/text";

export type Review = {
  review_id: string; revision_id: string; artifact_ids: string[]; kind: string;
  decision?: string;
  source_id?: string;
};

const statuses = { accept: "accepted", reject: "rejected", comment: "commented" } as const;

export function ReviewCard({ review, copy, decide, nextStep }: {
  review: Review; copy: Copy; nextStep?: string;
  decide: (review: Review, decision: string, comment: string) => Promise<void>;
}) {
  const [comment, setComment] = useState("");
  const [showComment, setShowComment] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(false);
  const label = review.kind === "variant_drawing" ? copy.variantDrawing : copy.originalDrawing;
  const status = review.decision && statuses[review.decision as keyof typeof statuses];

  async function submit(decision: string) {
    setSending(true);
    setError(false);
    try {
      await decide(review, decision, comment);
    } catch {
      setError(true);
    } finally {
      setSending(false);
    }
  }

  return <section className="review" data-decision={review.decision}>
    <div className="review-heading">
      <svg className="review-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M5 4h14v16H5zM8 16l7-7m-6 2 4 4m-2-6 1 1m1-3 1 1m1-3 2 2" />
      </svg>
      <strong>{label}</strong>
      <span className="review-status">{status ? copy[status] : copy.pending}</span>
    </div>
    {nextStep && <p className="review-next-step">{nextStep}</p>}
    {!review.decision && <>
      {showComment && <label className="review-comment">{copy.observation}
        <textarea value={comment} onChange={(event) => setComment(event.target.value)} />
      </label>}
      <div className="actions review-actions">
        <button type="button" className="primary" disabled={sending} onClick={() => void submit("accept")}>{copy.accept}</button>
        <button type="button" disabled={sending} onClick={() => void submit("reject")}>{copy.reject}</button>
        {showComment && <button type="button" disabled={sending || !comment.trim()} onClick={() => void submit("comment")}>{copy.comment}</button>}
        <button type="button" className="review-comment-toggle" aria-expanded={showComment} onClick={() => setShowComment(!showComment)}>
          {showComment ? copy.hideComment : copy.addComment}
        </button>
      </div>
    </>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
