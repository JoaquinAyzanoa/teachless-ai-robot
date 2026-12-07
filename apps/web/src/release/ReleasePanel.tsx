import { useState } from "react";
import { command, request, type Locale } from "../api/session";
import type { Copy } from "../i18n/text";

export type Release = {
  review_id: string; candidate_revision: string; geometry_revision: string; batch_id: string;
  program_digest: string; candidate_artifact_id: string;
};

export function ReleasePanel({ release, decision, copy, session, locale }: {
  release: Release; decision?: "accept" | "reject" | "comment"; copy: Copy; session: string; locale: Locale;
}) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [program, setProgram] = useState<string | null>(null);
  const base = `/api/v1/sessions/${session}/releases/${release.review_id}`;

  async function submit(action: "accept" | "reject" | "comment") {
    setBusy(true);
    setError(false);
    try {
      await command(session, "release", {
        review_id: release.review_id, candidate_revision: release.candidate_revision,
        batch_id: release.batch_id, program_digest: release.program_digest,
        decision: action, comment: comment || null,
      }, release.candidate_revision);
    } catch { setError(true); }
    finally { setBusy(false); }
  }

  async function view() {
    setError(false);
    if (program) { setProgram(null); return; }
    try {
      const file = await request(`/sessions/${session}/artifacts/${release.candidate_artifact_id}`);
      setProgram(JSON.stringify(file, null, 2));
    } catch { setError(true); }
  }

  return <section className="card release" aria-label={copy.finalReview}>
    <strong>{copy.finalReview}</strong>
    <p>{copy.scenarios} · 8/8</p>
    <button className="btn" onClick={() => void view()} aria-expanded={program !== null}>{copy.showProgram}</button>
    {program && <pre>{program}</pre>}
    {decision === "accept" ? <div className="actions">
      <a className="btn navy" href={`${base}/program`}>{copy.downloadProgram}</a>
      <a className="btn" href={`${base}/report?locale=${locale}`}>{copy.downloadReport}</a>
    </div> : decision === "reject" ? <p>{copy.reject}</p> : <>
      <label>{copy.observation}<textarea value={comment} onChange={(event) => setComment(event.target.value)} /></label>
      <div className="actions">
        <button className="btn navy" disabled={busy} onClick={() => void submit("accept")}>{copy.approveProgram}</button>
        <button className="btn" disabled={busy} onClick={() => void submit("reject")}>{copy.reject}</button>
        <button className="btn" disabled={busy || !comment.trim()} onClick={() => void submit("comment")}>{copy.comment}</button>
      </div>
    </>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
