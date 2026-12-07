import type { Copy } from "../i18n/text";
import { scenarioLabel } from "../i18n/labels";
import { diagnosticSummary, proposalDescription, proposalOrigin, type ValidationDecision, type ValidationRun } from "./validation";
import { ValidationOutcome } from "./ValidationOutcome";

export function ValidationActivity({ run, copy, locale, inspect }: {
  run: ValidationRun; copy: Copy; locale: string; inspect: () => void;
}) {
  const { batch, number, height } = run;
  const title = `${copy.validationRun} ${number}`;
  const passed = batch.results.filter(({ status }) => status === "passed").length;
  return <article className="chat-activity validation-activity" aria-label={title}>
    <header><strong>{title}</strong><span className={`pill ${passed === 8 ? "p-ok" : "p-warn"}`}>
      {passed}/8 {copy.passed.toLocaleLowerCase(locale)}
    </span></header>
    <p>{height == null ? copy.standardTransfer : `${copy.transferHeight} · ${height} mm`}</p>
    {batch.grip_profile === "gradual" && <p>{copy.gradualGrip}</p>}
    <ValidationOutcome batch={batch} copy={copy} locale={locale} />
    {batch.proposal && <p><b>{proposalOrigin(batch.proposal, copy)}</b> · {proposalDescription(batch.proposal, copy, locale)}</p>}
    <div className="validation-links">
      <button className="btn activity-action" type="button" onClick={inspect}>{copy.viewScenarios}</button>
      <details>
        <summary>{copy.scenarioResults}</summary>
        <ul>
          {batch.results.map((result) => <li key={result.scenario_id}>
            <strong>{scenarioLabel(result.scenario_id, copy)}</strong>
            <span>{result.diagnostic ? diagnosticSummary(result.diagnostic, copy, locale) : copy[result.status === "passed"
              ? "passed" : result.status === "inconclusive" ? "inconclusive" : "simulationIssue"]}</span>
          </li>)}
        </ul>
      </details>
    </div>
  </article>;
}

export function correctionMessage({ run, correction }: ValidationDecision, copy: Copy) {
  const labels = { accept: copy.correctionAccepted, reject: copy.correctionRejected,
    comment: copy.correctionCommented, revalidate: copy.revalidationRequested };
  const height = correction.transfer_height_mm;
  return [`${copy.validationRun} ${run.number}`, labels[correction.decision],
    correction.origin === "ai" ? copy.aiRecommendation
      : correction.grip_profile === "gradual" ? copy.gradualGrip
      : correction.decision !== "revalidate" && height != null ? `${height} mm` : undefined,
    correction.comment].filter(Boolean).join(" · ");
}
