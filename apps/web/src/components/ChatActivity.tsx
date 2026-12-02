import type { BaseEvent } from "@ag-ui/core";
import type { SessionEvent } from "../api/session";
import { geometryReason, operationError } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { custom } from "../state/sessionReducer";
import type { EvidenceTarget } from "../evidence/PointGraph";

type Step = { seq: number; label: string; cadStage?: boolean; status?: string; detail?: string[]; memories?: string[] };
type Activity = { id?: string; seq: number; operation?: string; run?: BaseEvent; steps: Step[] };

const operations: Partial<Record<string, keyof Copy>> = {
  preview_step: "stepPreview",
  build_step_original: "cadVerification",
  redraw_sheet: "drawing",
  build_original: "cadVerification",
  edit_parameter: "variantDrawing",
  discover_rules: "analyzeRules",
  validate_batch: "programCheck",
  simulate_reference: "simulation",
  prepare_step_simulation: "simulation",
  refresh_reference: "simulation",
  prepare_release: "finalReview",
};

const cadStages: Partial<Record<string, keyof Copy>> = {
  assigned: "cadAssigned", measuring: "geometryCheck", planning: "cadPlanning",
  building: "cadBuilding", verifying: "cadComparing", drawing: "cadDrawing",
};

export function chatActivity(events: SessionEvent[], copy: Copy) {
  const jobs = new Map<string, Activity>();
  const entries = new Map<number, Activity>();

  for (const { seq, event } of events) {
    const id = (event.metadata as { jobId?: string } | undefined)?.jobId;
    const queued = custom(event, "job.queued");
    const run = ["RUN_STARTED", "RUN_FINISHED", "RUN_ERROR"].includes(event.type) ? event : undefined;
    const step = activityStep(seq, event, copy);
    if (!queued && !run && !step) continue;
    if (!id) {
      if (step) entries.set(seq, { seq, steps: [step] });
      continue;
    }

    // The first actual run event follows the user's message in the transcript.
    let job = jobs.get(id);
    if (!job) {
      job = { id, seq, operation: queued?.operation, steps: [] };
      jobs.set(id, job);
    }
    if (run || step) {
      if (!job.run && !job.steps.length) {
        job.seq = seq;
        entries.set(seq, job);
      }
      if (run) job.run = run;
      if (step) job.steps.push(step);
    }
  }
  return entries;
}

function activityStep(seq: number, event: BaseEvent, copy: Copy): Step | undefined {
  const stage = custom(event, "cad.stage");
  const stageLabel = typeof stage?.stage === "string" ? cadStages[stage.stage] : undefined;
  if (stageLabel) return { seq, label: copy[stageLabel], cadStage: true };
  const tool = custom(event, "tool.status");
  if (tool) return { seq,
    label: tool.name === "submit_result" ? copy.resultCheck : copy.operation,
    status: tool.status === "completed" ? copy.complete : copy.failure,
  };
  const cad = custom(event, "cad.attempt");
  if (cad) {
    const diagnostic = cad.diagnostic;
    let detail: string[] | undefined;
    if (Array.isArray(diagnostic)) {
      detail = diagnostic.map(({ reason, expected_mm, actual_mm }) => {
        const label = geometryReason(reason, copy);
        return typeof expected_mm === "number" && typeof actual_mm === "number"
          ? `${label} · ${expected_mm} → ${actual_mm} mm` : label;
      });
    } else if (typeof diagnostic?.distance_mm === "number") {
      detail = [`${copy.measuredDifference} · ${diagnostic.distance_mm.toFixed(2)} mm`];
    }
    return { seq, label: `${copy.cadAttempt} ${cad.attempt}`,
      detail, status: cad.status === "passed" ? copy.complete : copy.pending };
  }
  const progress = custom(event, "job.progress");
  if (progress) return { seq, label: progress.message === "Measuring original geometry"
    ? copy.geometryCheck : copy.workerStatus };
  const memory = custom(event, "memory.consulted");
  if (memory) return { seq, label: copy.evidence, memories: memory.memory_ids };
  if (custom(event, "rules.analyzing")) return { seq, label: copy.analyzeRules };
  const replay = custom(event, "release.replaying");
  if (replay?.finished === 8) return { seq, label: `${copy.replaying} · 8/8` };
}

export function ChatActivity({ activity, copy, invoke, onEvidence }: {
  activity: Activity; copy: Copy;
  invoke: (kind: string, payload: object) => void; onEvidence: (target: EvidenceTarget) => void;
}) {
  const { id, operation, run, steps } = activity;
  const running = run?.type === "RUN_STARTED";
  const failed = run?.type === "RUN_ERROR";
  const { code, message } = (run ?? {}) as { code?: string; message?: string };
  const labelKey = operation ? operations[operation] : undefined;
  const stage = [...steps].reverse().find((step) => step.cadStage);
  const label = stage ? copy.cadAgent : labelKey ? copy[labelKey] : copy.activity;
  const status = running ? copy.working : failed ? code === "cancelled" ? copy.cancelled : copy.failure
    : run?.type === "RUN_FINISHED" ? copy.complete : undefined;
  if (!running && !failed && !steps.length) return null;
  const error = failed && code !== "cancelled" && message ? operationError(message, copy) : undefined;

  return <div className="job chat-activity" data-job-id={id} data-state={running ? "running" : failed ? code : "completed"}>
    <div className="activity-body">
      {steps.length || error ? <details>
        <summary><span>{label}{running && stage && ` · ${stage.label}`}</span>{status && <span className="job-status">{status}</span>}</summary>
        {steps.length > 0 && <ol>{steps.map((step) => <li key={step.seq}>
          <div className="activity-step"><span>{step.label}</span>{step.status && <small>{step.status}</small>}</div>
          {step.detail?.map((message, index) => <p key={index}>{message}</p>)}
          {step.memories?.map((memory, index) => <button key={memory}
            onClick={() => onEvidence({ kind: "memory", memory })}>{copy.openSource} {index + 1}</button>)}
        </li>)}</ol>}
        {error && <p className="activity-error">{error}</p>}
      </details> : <div className="activity-summary"><span>{label}</span><span className="job-status">{status}</span></div>}
    </div>
    {id && running && <button className="activity-action" onClick={() => invoke("cancel", { job_id: id })}>{copy.cancel}</button>}
    {id && code === "failed" && <button className="activity-action" onClick={() => invoke("retry", { job_id: id })}>{copy.retry}</button>}
  </div>;
}
