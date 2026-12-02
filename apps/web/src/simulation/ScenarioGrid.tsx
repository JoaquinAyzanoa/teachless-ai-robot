import { lazy, Suspense, useState } from "react";
import { command, type SessionEvent } from "../api/session";
import { scenarioLabel } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { diagnosticSummary, proposalDescription, proposalSource, type Correction, type Result,
  type SimulationProgress, type ValidationRun } from "./validation";
import { ValidationOutcome } from "./ValidationOutcome";

const RobotPlayback = lazy(() => import("../viewer/RobotPlayback").then(({ RobotPlayback }) => ({ default: RobotPlayback })));

const LEGACY_IDS = ["A-base0", "A-base90", "A-left", "A-right", "B-base0", "B-base90", "B-left", "B-right"];

export function OriginalPlayback({ result, session, copy, locale }: {
  result: Result; session: string; copy: Copy; locale: string;
}) {
  const measured = result.apertures_mm?.close ?? result.grasp?.width_mm;
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  return <section className="simulation-grid" aria-label={copy.originalSimulation}>
    <div className="original-simulation-summary">
      {result.yaw_deg != null && <span>{copy.initialRotation} · {format.format(result.yaw_deg)}°</span>}
      {result.centering && <span>{copy.residualRotation} · {format.format(result.centering.residual_angle_deg)}°</span>}
      {result.pad_gaps_mm && <span>{copy.bilateralContact}</span>}
      {measured != null && <span>{copy.graspWidth} · {format.format(measured)} mm</span>}
    </div>
    <Suspense fallback={<p>{copy.connect}</p>}>
      <RobotPlayback key={result.trajectory} session={session} artifactId={result.trajectory} copy={copy} />
    </Suspense>
  </section>;
}

export function ScenarioGrid({ run, session, copy, locale, progress, interruption, historical,
  canCorrect, canRevalidate, decision, events, onRerun }: {
  run?: ValidationRun; session: string; copy: Copy; locale: string; progress?: SimulationProgress;
  interruption?: string;
  historical: boolean; canCorrect: boolean; canRevalidate: boolean; decision?: Correction; events: SessionEvent[];
  onRerun: () => void;
}) {
  const [selectedId, setSelectedId] = useState<string>();
  const batch = run?.batch;
  const results = batch?.results ?? [];
  const ids = batch ? (batch.scenario_ids ?? LEGACY_IDS) : (progress?.scenario_ids ?? []);
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
  const detail = results.find((result) => result.scenario_id === selectedId);
  const measured = detail?.apertures_mm?.close ?? detail?.grasp?.width_mm;
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [submittedJob, setSubmittedJob] = useState<string>();
  const jobFailed = !!submittedJob && events.some(({ event }) => event.type === "RUN_ERROR" &&
    (event.metadata as { jobId?: string } | undefined)?.jobId === submittedJob);
  const pending = busy || (!!submittedJob && !jobFailed);
  const passed = results.length ? results.filter((result) => result.status === "passed").length : progress?.passed ?? 0;
  async function correct(choice: Correction["decision"]) {
    if (!batch) return;
    setBusy(true);
    setError(false);
    try {
      const response = await command(session, "correct_simulation", { artifact_id: batch.artifact_id, decision: choice, comment },
        batch.geometry_revision);
      if (choice !== "comment") setSubmittedJob(response.job_id);
      if (choice === "accept" || choice === "revalidate") onRerun();
      setComment("");
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  return <section className="simulation-grid" aria-label={copy.scenarios}>
    <strong>{!batch && interruption ? copy.validationInterrupted : `${copy.scenarios} · ${passed}/8`}</strong>
    {run && <div className="original-simulation-summary">
      {historical && <span>{copy.historicalRun} · {run.number}</span>}
      <span>{run.height == null ? copy.standardTransfer : `${copy.transferHeight} · ${run.height} mm`}</span>
      {batch?.grip_profile === "gradual" && <span>{copy.gradualGrip}</span>}
    </div>}
    {canRevalidate && <div><button className="primary" disabled={pending} onClick={() => void correct("revalidate")}>
      {pending ? copy.working : copy.revalidateCell}
    </button></div>}
    {batch && <ValidationOutcome batch={batch} copy={copy} locale={locale} showRecovery={!canRevalidate} />}
    {!batch && interruption && <p role="status">{interruption}</p>}
    {(batch || !interruption) && <div className="scenario-cards">
      {ids.map((id) => {
        const card = results.find((r) => r.scenario_id === id);
        return <button type="button" className="scenario-card" key={id} disabled={!card}
          aria-pressed={detail?.scenario_id === id} onClick={() => card && setSelectedId(id)}>
          <b>{scenarioLabel(id, copy)}</b>
          {card && <span className={`scenario-icon ${card.status}`}>
            {card.status === "passed" ? "✓" : card.status === "failed" ? "×" : "?"}
          </span>}
          <span>{card?.diagnostic ? diagnosticSummary(card.diagnostic, copy, locale)
            : card ? copy.complete : copy.working}</span>
        </button>;
      })}
    </div>}
    {detail && <div>
      <p><strong>{scenarioLabel(detail.scenario_id, copy)}</strong></p>
      {detail.diagnostic && <p>{diagnosticSummary(detail.diagnostic, copy, locale)}</p>}
      {measured != null && <p>{copy.graspWidth} · {format.format(measured)} mm</p>}
      {detail.centering && <p>{copy.residualRotation} · {format.format(detail.centering.residual_angle_deg)}°</p>}
      <Suspense fallback={<p>{copy.connect}</p>}>
        <RobotPlayback key={detail.trajectory} session={session} artifactId={detail.trajectory} copy={copy}
          initialTime={selectedId ? detail.diagnostic?.time : 0} showDiagnostic={false} />
      </Suspense>
    </div>}
    {batch?.proposal && canCorrect && decision?.decision !== "reject" && <section className="card rule-review">
      <strong>{copy.agentRecommendation} · {copy.proposedCorrection}</strong>
      <p>{proposalDescription(batch.proposal, copy)}</p>
      {proposalSource(batch.proposal, copy) && <small>{proposalSource(batch.proposal, copy)}</small>}
      <label>{copy.observation}<textarea value={comment} onChange={(event) => setComment(event.target.value)} /></label>
      <div className="actions">
        <button className="primary" onClick={() => void correct("accept")} disabled={pending}>{copy.acceptCorrection}</button>
        <button onClick={() => void correct("reject")} disabled={pending}>{copy.reject}</button>
        <button onClick={() => void correct("comment")} disabled={pending || !comment.trim()}>{copy.comment}</button>
      </div>
    </section>}
    {(error || jobFailed) && <span role="alert">{copy.actionError}</span>}
  </section>;
}
