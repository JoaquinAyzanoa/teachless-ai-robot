import { useState } from "react";
import type { Copy } from "../i18n/text";

export type Review = {
  review_id: string; revision_id: string; artifact_ids: string[]; kind: string;
  decision?: string;
  source_id?: string;
};

export function ReviewCard({ review, copy, decide }: {
  review: Review; copy: Copy;
  decide: (review: Review, decision: string, comment: string) => Promise<void>;
}) {
  const [comment, setComment] = useState("");
  const [sending, setSending] = useState(null as string | null);
  const [error, setError] = useState(false);
  async function submit(decision: string) {
    setSending(decision);
    setError(false);
    try {
      await decide(review, decision, comment);
    } catch {
      setError(true);
    } finally {
      setSending(null);
    }
  }
  return (
    <section className="card review">
      <strong>{review.kind.replaceAll("_", " ")} · {review.revision_id}</strong>
      <p>{review.decision ? copy[review.decision as "accept" | "reject" | "comment"] : copy.pending}</p>
      {!review.decision && <>
        <label>{copy.observation}<textarea value={comment} onChange={(e) => setComment(e.target.value)} /></label>
        <div className="actions">
          <button type="button" className="primary" disabled={sending !== null} onClick={() => void submit("accept")}>{copy.accept}</button>
          <button type="button" disabled={sending !== null} onClick={() => void submit("reject")}>{copy.reject}</button>
          <button type="button" disabled={sending !== null || !comment.trim()} onClick={() => void submit("comment")}>{copy.comment}</button>
        </div>
      </>}
      {error && <span role="alert">{copy.actionError}</span>}
    </section>
  );
}
