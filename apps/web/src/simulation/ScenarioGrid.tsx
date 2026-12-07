import { lazy, Suspense, useLayoutEffect, useRef, useState } from "react";
import type { BaseEvent } from "@ag-ui/core";
import { command, type SessionEvent } from "../api/session";
import { scenarioLabel } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { diagnosticSummary, proposalDescription, proposalOrigin, type Correction, type Result,
  type SimulationProgress, type ValidationRun } from "./validation";
import { ValidationOutcome } from "./ValidationOutcome";
import { custom } from "../state/sessionReducer";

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
  canCorrect, canRevalidate, decision, events, onRerun, gripAdviceJob }: {
  run?: ValidationRun; session: string; copy: Copy; locale: string; progress?: SimulationProgress;
  interruption?: string;
  historical: boolean; canCorrect: boolean; canRevalidate: boolean; decision?: Correction; events: SessionEvent[];
  onRerun: () => void;
  gripAdviceJob?: BaseEvent;
}) {
  const [selectedId, setSelectedId] = useState<string>();
  const batch = run?.batch;
  const results = batch?.results ?? [];
  const ids = batch ? (batch.scenario_ids ?? LEGACY_IDS) : (progress?.scenario_ids ?? []);
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
  const detail = results.find((result) => result.scenario_id === selectedId);
  const detailView = useRef<HTMLDivElement>(null);
  const measured = detail?.apertures_mm?.close ?? detail?.grasp?.width_mm;
  const [comment, setComment] = useState("");
  const [showComment, setShowComment] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [submittedJob, setSubmittedJob] = useState<string>();
  const [requestedAdvice, setRequestedAdvice] = useState(false);
  const jobFailed = !!submittedJob && events.some(({ event }) => event.type === "RUN_ERROR" &&
    (event.metadata as { jobId?: string } | undefined)?.jobId === submittedJob);
  const pending = busy || (!!submittedJob && !jobFailed);
  const askingForAdvice = gripAdviceJob?.type === "RUN_STARTED" || !!(gripAdviceJob && custom(gripAdviceJob, "job.queued"))
    || (requestedAdvice && !gripAdviceJob);
  const failedAdviceId = gripAdviceJob?.type === "RUN_ERROR" && "code" in gripAdviceJob && gripAdviceJob.code === "failed"
    ? (gripAdviceJob.metadata as { jobId?: string } | undefined)?.jobId : undefined;
  const canAskForAdvice = canCorrect && !!batch?.agent_recommendation && !batch.proposal && !batch.gripAdvice;
  const passed = results.length ? results.filter((result) => result.status === "passed").length : progress?.passed ?? 0;
  useLayoutEffect(() => {
    detailView.current?.scrollIntoView({ block: "start" });
  }, [selectedId]);
  function inspectScenario(id: string) {
    if (selectedId === id) detailView.current?.scrollIntoView({ block: "start" });
    else setSelectedId(id);
  }
  async function askForAdvice() {
    if (!batch) return;
    setBusy(true);
    setError(false);
    try {
      if (failedAdviceId) await command(session, "retry", { job_id: failedAdviceId }, batch.geometry_revision);
      else await command(session, "propose_grip_adjustment", { artifact_id: batch.artifact_id }, batch.geometry_revision);
      setRequestedAdvice(true);
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  async function correct(choice: Correction["decision"]) {
    if (!batch) return;
    setBusy(true);
    setError(false);
    try {
      const proposal = batch.proposal;
      const response = await command(session, "correct_simulation", {
        artifact_id: batch.artifact_id, decision: choice, comment,
        ...(choice !== "revalidate" && proposal && "origin" in proposal ? { proposal_id: proposal.proposal_id } : {}),
      },
        batch.geometry_revision);
      if (choice !== "comment") setSubmittedJob(response.job_id);
      if (choice === "accept" || choice === "revalidate") onRerun();
      setComment("");
      setShowComment(false);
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
    {canRevalidate && <div><button className="btn navy" disabled={pending} onClick={() => void correct("revalidate")}>
      {pending ? copy.working : copy.revalidateCell}
    </button></div>}
    {batch && <ValidationOutcome batch={batch} copy={copy} locale={locale}
      showRecovery={!canRevalidate} inspectScenario={inspectScenario} />}
    {canAskForAdvice && <div>
      {askingForAdvice ? <p role="status">{copy.waitingForGripAI}</p>
        : gripAdviceJob && <p role="status">{copy.gripAIUnavailable}</p>}
      {!askingForAdvice && (!gripAdviceJob || failedAdviceId) && <button type="button" className="btn navy"
        disabled={busy} onClick={() => void askForAdvice()}>{failedAdviceId ? copy.retry : copy.askGripAI}</button>}
    </div>}
    {batch?.proposal && (canCorrect || "origin" in batch.proposal) && <section className="card rule-review grip-review">
      <strong>{proposalOrigin(batch.proposal, copy)}</strong>
      <p>{proposalDescription(batch.proposal, copy, locale)}</p>
      {"origin" in batch.proposal && <details>
        <summary>{copy.gripAIPurpose}</summary>
        <p>{batch.proposal.reason.replace(/\b([mp])(\d+)\b/g, (_, sign, angle) => `${sign === "m" ? "−" : "+"}${angle}°`)}</p>
      </details>}
      {canCorrect && decision?.decision !== "reject" && <>
        {"origin" in batch.proposal && <p>{copy.gripAIRecheck}</p>}
        {showComment && <label>{copy.observation}
          <textarea value={comment} onChange={(event) => setComment(event.target.value)} />
        </label>}
        <div className="actions">
          <button className="btn navy" onClick={() => void correct("accept")} disabled={pending}>{copy.acceptCorrection}</button>
          <button className="btn" onClick={() => void correct("reject")} disabled={pending}>{copy.reject}</button>
          {showComment && <button className="btn" onClick={() => void correct("comment")}
            disabled={pending || !comment.trim()}>{copy.comment}</button>}
          <button className="btn" type="button" aria-expanded={showComment} onClick={() => setShowComment(!showComment)}>
            {showComment ? copy.hideComment : copy.addComment}
          </button>
        </div>
      </>}
    </section>}
    {!batch && interruption && <p role="status">{interruption}</p>}
    {(batch || !interruption) && <div className="scenario-cards">
      {ids.map((id) => {
        const card = results.find((r) => r.scenario_id === id);
        return <button type="button" className="feat scenario-card" key={id} disabled={!card}
          aria-pressed={detail?.scenario_id === id} onClick={() => card && inspectScenario(id)}>
          <b>{scenarioLabel(id, copy)}</b>
          {card && <span className={`scenario-icon ${card.status}`}>
            {card.status === "passed" ? "✓" : card.status === "failed" ? "×" : "?"}
          </span>}
          <span>{card?.diagnostic ? diagnosticSummary(card.diagnostic, copy, locale)
            : card ? copy.complete : copy.working}</span>
        </button>;
      })}
    </div>}
    {detail && <div ref={detailView}>
      <p><strong>{scenarioLabel(detail.scenario_id, copy)}</strong></p>
      {detail.diagnostic && <p>{diagnosticSummary(detail.diagnostic, copy, locale)}</p>}
      {measured != null && <p>{copy.graspWidth} · {format.format(measured)} mm</p>}
      {detail.centering && <p>{copy.residualRotation} · {format.format(detail.centering.residual_angle_deg)}°</p>}
      <Suspense fallback={<p>{copy.connect}</p>}>
        <RobotPlayback key={detail.scenario_id} session={session} artifactId={detail.trajectory} copy={copy}
          initialTime={detail.diagnostic?.time} showDiagnostic={false} />
      </Suspense>
    </div>}
    {(error || jobFailed) && <span role="alert">{copy.actionError}</span>}
  </section>;
}
