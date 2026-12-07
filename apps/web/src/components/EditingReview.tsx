import { useState } from "react";
import { command } from "../api/session";
import type { Copy } from "../i18n/text";

export function EditingReview({ copy, session, revision, disabled }: {
  copy: Copy; session: string; revision: string; disabled: boolean;
}) {
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState(false);

  async function finish() {
    setSubmitted(true);
    setError(false);
    try {
      await command(session, "editing_decision", { decision: "finish" }, revision);
    } catch {
      setError(true);
      setSubmitted(false);
    }
  }

  return <section className="review" aria-label={copy.finishEditingQuestion}>
    <div className="review-heading"><strong>{copy.finishEditingQuestion}</strong></div>
    <p>{copy.editingQuestionDetail}</p>
    <div className="actions review-actions">
      <button type="button" className="btn navy" disabled={disabled || submitted} onClick={() => void finish()}>
        {copy.finishEditing}
      </button>
    </div>
    {submitted && <p role="status">{copy.working}</p>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
