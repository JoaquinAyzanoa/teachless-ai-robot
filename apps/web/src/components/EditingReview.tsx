import { useState } from "react";
import { command } from "../api/session";
import type { Copy } from "../i18n/text";

export function EditingReview({ copy, session, revision, keepEditing, disabled }: {
  copy: Copy; session: string; revision: string; keepEditing: boolean; disabled: boolean;
}) {
  const [submitted, setSubmitted] = useState<"keep_editing" | "finish">();
  const [error, setError] = useState(false);

  async function decide(decision: "keep_editing" | "finish") {
    setSubmitted(decision);
    setError(false);
    try {
      await command(session, "editing_decision", { decision }, revision);
    } catch {
      setError(true);
      setSubmitted(undefined);
    }
  }

  const waiting = disabled || submitted === "finish" || (submitted === "keep_editing" && !keepEditing);
  return <section className="review" aria-label={copy.finishEditingQuestion}>
    <div className="review-heading"><strong>{copy.finishEditingQuestion}</strong></div>
    <p>{keepEditing ? copy.editingStillOpen : copy.editingQuestionDetail}</p>
    <div className="actions review-actions">
      {!keepEditing && <button type="button" disabled={waiting} onClick={() => void decide("keep_editing")}>
        {copy.keepEditing}
      </button>}
      <button type="button" className="primary" disabled={waiting} onClick={() => void decide("finish")}>
        {copy.finishEditing}
      </button>
    </div>
    {submitted === "finish" && <p role="status">{copy.working}</p>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
