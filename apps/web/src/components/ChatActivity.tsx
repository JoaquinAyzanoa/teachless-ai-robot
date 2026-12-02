import { useEffect, useState } from "react";
import { request, type Locale } from "../api/session";
import type { EvidenceTarget } from "../evidence/PointGraph";
import type { Copy } from "../i18n/text";
import { actorLabels, traceStatus, traceTitle, type Activity, type Actor, type Outcome, type Step } from "../state/executionTrace";

const glyphs = {
  director: "M4 13l6-9 10 5-6 10-10-6Z M10 4l4 15M4 13l16-4",
  cad: "M12 3 21 8v8l-9 5-9-5V8l9-5ZM3 8l9 5 9-5m-9 5v8",
  rules: "M6 4h12v16H6zM9 8h6m-6 4h6m-6 4h4",
  simulator: "M3 16h4l3-9 4 11 3-6h4",
  system: "M5 5h14v14H5zM8 9l2 3-2 3m5 0h3",
  handoff: "M3 8h14m-4-4 4 4-4 4m8 4H7m4-4-4 4 4 4",
  stage: "M6 5h12v14H6zM9 9h6m-6 4h5",
  tool: "m7 8-4 4 4 4m10-8 4 4-4 4m-3-10-4 12",
  check: "m5 12 4 4L19 6",
  evidence: "M10 14 8 16a3 3 0 0 1-4-4l4-4a3 3 0 0 1 4 0m0 8a3 3 0 0 0 4 0l4-4a3 3 0 0 0-4-4l-2 2m-5 5 6-6",
  scenario: "M3 12h4l3-6 4 12 3-6h4",
  output: "M6 4h9l3 3v13H6zM14 4v5h4M9 13h6m-6 3h4",
  chevron: "m9 6 6 6-6 6",
} satisfies Record<Actor | Step["kind"] | "chevron", string>;

export function TraceIcon({ name, size = 16 }: { name: keyof typeof glyphs; size?: number }) {
  return <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={glyphs[name]} />
  </svg>;
}

function duration(ms: number, locale: Locale) {
  return new Intl.NumberFormat(locale, { style: "unit", unit: "second", maximumFractionDigits: 1 }).format(ms / 1000);
}

function TraceTime({ started, ended, active, locale }: {
  started: number; ended?: number; active: boolean; locale: Locale;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active, started]);

  const elapsed = active ? Math.floor(Math.max(0, now - started) / 1000) * 1000 : (ended ?? started) - started;
  return active || elapsed >= 100
    ? <time className="trace-time" dateTime={`PT${elapsed / 1000}S`}>{duration(elapsed, locale)}</time>
    : null;
}

const outcomeLabels: Record<Outcome, keyof Copy> = {
  running: "working", completed: "complete", failed: "failure", inconclusive: "needsAdjustment",
  interrupted: "interrupted",
};

type CadProposal = { script: string; parameters_mm?: Record<string, number> };

function CadQueryCode({ session, artifactId, copy }: { session: string; artifactId: string; copy: Copy }) {
  const [expanded, setExpanded] = useState(false);
  const [proposal, setProposal] = useState<CadProposal>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!expanded || proposal || failed) return;
    const controller = new AbortController();
    request<CadProposal>(`/sessions/${session}/artifacts/${encodeURIComponent(artifactId)}`, {
      signal: controller.signal,
    }).then((result) => {
      if (typeof result?.script !== "string") throw new Error("Missing CadQuery source");
      if (!controller.signal.aborted) setProposal(result);
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [artifactId, expanded, failed, proposal, session]);

  return <details className="trace-code" onToggle={(event) => setExpanded(event.currentTarget.open)}>
    <summary><TraceIcon name="tool" size={14} />{copy.cadCode}</summary>
    {expanded && (proposal ? <>
      <pre tabIndex={0} aria-label={copy.cadCode}><code>{proposal.script}</code></pre>
      {proposal.parameters_mm && Object.keys(proposal.parameters_mm).length > 0 && <>
        <p>{copy.cadParameters}</p>
        <pre tabIndex={0} aria-label={copy.cadParameters}><code>{JSON.stringify(proposal.parameters_mm, null, 2)}</code></pre>
      </>}
    </> : failed ? <div className="trace-code-error">
      <span role="alert">{copy.cadCodeUnavailable}</span>
      <button onClick={() => setFailed(false)}>{copy.retry}</button>
    </div> : <p role="status">{copy.loadingCadCode}</p>)}
  </details>;
}

function Assignee({ actor, copy }: { actor: Actor; copy: Copy }) {
  return <span className="trace-assignee" data-actor={actor}>{copy[actorLabels[actor]]}</span>;
}

function StepRow({ step, copy, locale, session, onEvidence }: {
  step: Step; copy: Copy; locale: Locale; session: string; onEvidence: (target: EvidenceTarget) => void;
}) {
  const outcome = step.outcome && copy[step.kind === "scenario" && step.outcome === "completed" ? "passed"
    : step.kind === "scenario" && step.outcome === "inconclusive" ? "inconclusive" : outcomeLabels[step.outcome]];
  const tokens = step.memoryTokens;
  const format = new Intl.NumberFormat(locale);
  return <li className="trace-step" data-kind={step.kind} data-outcome={step.outcome}>
    <span className="trace-step-icon"><TraceIcon name={step.kind} size={14} /></span>
    <div className="trace-step-content">
      <div className="trace-step-line">
        <span className="trace-step-title">{step.label}{step.kind === "handoff" && step.actor && <>
          {" "}<Assignee actor={step.actor} copy={copy} />
        </>}</span>
        {step.engine && <span className="trace-engine">{step.engine}</span>}
        {tokens && <span className="trace-count" title={copy.memoryTokenDetails
          .replace("{selected}", format.format(tokens.selected)).replace("{eligible}", format.format(tokens.eligible))}>
          {copy.memoryTokensSaved.replace("{tokens}", format.format(tokens.eligible - tokens.selected))}
        </span>}
        {outcome && <span className="trace-outcome">{outcome}</span>}
        {step.duration !== undefined && step.duration >= 100 &&
          <time className="trace-time" dateTime={`PT${step.duration / 1000}S`}>{duration(step.duration, locale)}</time>}
      </div>
      {step.detail?.map((message, index) => <p key={index}>{message}</p>)}
      {step.cadProposal && <CadQueryCode key={step.cadProposal} session={session} artifactId={step.cadProposal} copy={copy} />}
      {!!step.memories?.length && <div className="trace-sources">
        {step.memories.map((memory, index) => <button key={memory}
          onClick={() => onEvidence({ kind: "memory", memory })}>{copy.openSource} {index + 1}</button>)}
      </div>}
    </div>
  </li>;
}

export function ChatActivity({ activity, copy, locale, session, invoke, onEvidence }: {
  activity: Activity; copy: Copy; locale: Locale; session: string;
  invoke: (kind: string, payload: object) => void; onEvidence: (target: EvidenceTarget) => void;
}) {
  const { id, actor, state, steps, progress } = activity;
  const [disclosure, setDisclosure] = useState<boolean>();
  const active = state === "running" || state === "cancelling";
  const last = steps[steps.length - 1];
  const current = active && !progress && last && last.seq >= (activity.runStartSeq ?? 0)
    && (last.kind === "stage" || last.outcome === "running") ? last : undefined;
  const history = current ? steps.slice(0, -1) : steps;
  const open = disclosure ?? active;
  const expandable = history.length > 0;
  const assignee = steps.find((step) => step.kind === "handoff" && step.seq >= (activity.runStartSeq ?? 0))?.actor;
  const title = traceTitle(activity, copy);
  const capacityBlocked = state === "completed" && activity.capacityBlocked;
  const cadBlocked = state === "completed" ? activity.cadBlocked : undefined;
  const stateText = state === "completed" && activity.awaitingClarification ? copy.awaitingClarification
    : state === "failed" && activity.operation === "validate_batch" ? copy.validationInterrupted
    : capacityBlocked || cadBlocked ? copy.needsAdjustment : traceStatus(state, copy);
  const verified = state === "completed" && !open
    ? [...steps].reverse().find((step) => step.kind === "check" && step.outcome === "completed" && step.detail?.length)
    : undefined;
  const passCount = progress?.passed === undefined ? undefined : `${progress.passed}/8 ${copy.passed.toLocaleLowerCase(locale)}`;

  const issues = !!cadBlocked || capacityBlocked || activity.awaitingClarification ||
    (state === "completed" && progress?.passed !== undefined && progress.passed < progress.finished);

  return <article className="chat-activity" data-job-id={id} data-state={state} data-issues={issues || undefined}>
    <div className="trace-head">
      <span className="trace-actor-icon" data-actor={actor}><TraceIcon name={actor} size={19} /></span>
      <div className="trace-heading">
        <strong>{title}</strong>
        {assignee ? <span className="trace-assignment">{copy.assignedTo} <Assignee actor={assignee} copy={copy} /></span>
          : copy[actorLabels[actor]] !== title && <span>{copy[actorLabels[actor]]}</span>}
      </div>
      <div className="trace-meta">
        <span className="trace-status" aria-live="polite"><span aria-hidden="true" />{stateText}</span>
        {activity.started != null && <TraceTime started={activity.started} ended={activity.ended} active={active} locale={locale} />}
      </div>
    </div>
    {(current || progress) && <div className="trace-current" aria-live="polite" aria-atomic="true">
      <TraceIcon name={current?.kind ?? "scenario"} size={16} />
      <div>
        <div className="trace-current-line">
          <strong>{progress ? copy.checkScenarios : current?.label}</strong>
          {progress
            ? <span className="trace-time">{progress.finished}/8</span>
            : current?.engine && <span className="trace-engine">{current.engine}</span>}
          {!active && passCount && <span className="trace-count">{passCount}</span>}
        </div>
        {active && progress &&
          <progress aria-label={copy.checkScenarios} value={progress.finished} max={8} />}
      </div>
    </div>}
    {cadBlocked && <p className="trace-cad-note" role="status">{copy.cadUnverified}{" "}
      {cadBlocked.stopReason === "no_progress" && <>{copy.cadNoProgress}{" "}</>}
      {cadBlocked.stopReason === "attempt_limit" && <>{copy.cadAttemptLimit}{" "}</>}
      {activity.operation === "build_original" ? copy.cadCorrectSketch : copy.cadCorrectStep}
    </p>}
    {verified && !cadBlocked && <div className="trace-result">
      <TraceIcon name="check" size={14} />{verified.detail?.[0]}
    </div>}
    {activity.error && <p className="activity-error" role="status">{activity.error}</p>}
    {(expandable || (id && (active || state === "failed" || state === "queued"))) && <div className="trace-footer">
      {expandable && <button className="trace-disclosure" aria-expanded={open}
        onClick={() => setDisclosure(!open)}>
        <TraceIcon name="chevron" size={14} />
        {copy.activity} {history.length > 0 && <span className="trace-count">{history.length}</span>}
      </button>}
      {id && (state === "running" || state === "queued") &&
        <button className="activity-action" onClick={() => invoke("cancel", { job_id: id })}>{copy.cancel}</button>}
      {id && state === "failed" &&
        <button className="activity-action" onClick={() => invoke("retry", { job_id: id })}>{copy.retry}</button>}
    </div>}
    {expandable && open && <div className="trace-body">
      {!!history.length && <ol>{history.map((step) =>
        <StepRow key={step.seq} step={step} copy={copy} locale={locale} session={session} onEvidence={onEvidence} />)}</ol>}
    </div>}
  </article>;
}
