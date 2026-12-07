import type { BaseEvent } from "@ag-ui/core";
import type { SessionEvent } from "../api/session";
import { dimensionLabel, displayExplanation, geometryReason, operationError, scenarioLabel, simulationReason, validationInterruption } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { custom, previouslyApprovedDrawings } from "./sessionReducer";

export type Actor = "director" | "cad" | "rules" | "simulator" | "system";
export type State = "queued" | "running" | "cancelling" | "completed" | "failed" | "cancelled" | "superseded";
export type Outcome = "running" | "completed" | "failed" | "inconclusive" | "interrupted";
export type Step = {
  seq: number; kind: "handoff" | "stage" | "tool" | "check" | "evidence" | "scenario" | "output";
  label: string; actor?: Actor; engine?: string; outcome?: Outcome;
  detail?: string[]; cadProposal?: string; duration?: number; started?: number;
  memoryTokens?: { eligible: number; selected: number };
};

export type Activity = {
  id?: string; seq: number; operation?: string; state: State; actor: Actor;
  started?: number; ended?: number; runStartSeq?: number; error?: string; steps: Step[];
  progress?: { finished: number; passed?: number }; action?: string; drawingRevision?: string;
  capacityBlocked?: boolean;
  cadBlocked?: { stopReason?: string };
  awaitingClarification?: boolean;
  followUp?: string;
};

const operationLabels: Partial<Record<string, keyof Copy>> = {
  chat: "director", preview_step: "stepPreview", build_original: "originalDrawing", build_step_original: "originalDrawing",
  edit_parameter: "variantDrawing", redraw_sheet: "drawing", discover_rules: "analyzeRules",
  compile_candidate: "candidate", validate_batch: "programCheck", correct_simulation: "proposedCorrection",
  propose_grip_adjustment: "analyzeGrip",
  simulate_reference: "originalSimulation", prepare_step_simulation: "originalSimulation",
  prepare_release: "finalReview", answer_fields: "missingMeasures", review_rules: "ruleReview",
  clarify_sketch: "clarifySketch",
  correct_rule: "calculatePoints", status_probe: "workerStatus",
};

export const actorLabels: Record<Actor, keyof Copy> = {
  director: "director", cad: "cadAgent", rules: "rulesAgent", simulator: "simulator", system: "activity",
};

const stateLabels: Record<State, keyof Copy> = {
  queued: "queued", running: "working", cancelling: "cancelling", completed: "complete",
  failed: "failure", cancelled: "cancelled", superseded: "superseded",
};

export function traceStatus(state: State, copy: Copy) {
  return copy[stateLabels[state]];
}

export function traceTitle(activity: Activity, copy: Copy) {
  if (activity.capacityBlocked) return copy.checkCapacity;
  const operation = activity.operation ?? "";
  if (operation === "chat" && activity.actor === "cad") {
    if (activity.action === "answer_sketch") return copy.answerSketch;
    return activity.action === "read_sketch" ? copy.readSketch : copy.originalDrawing;
  }
  return copy[operationLabels[operation] ?? actorLabels[activity.actor]];
}

function actorFor(operation?: string): Actor {
  switch (operation) {
    case "chat":
    case "clarify_sketch":
    case "propose_grip_adjustment": return "director";
    case "build_original":
    case "build_step_original":
    case "edit_parameter": return "cad";
    case "discover_rules":
    case "compile_candidate": return "rules";
    case "simulate_reference":
    case "prepare_step_simulation":
    case "validate_batch":
    case "prepare_release": return "simulator";
    default: return "system";
  }
}

const cadStages: Partial<Record<string, [keyof Copy, string?]>> = {
  measuring: ["geometryCheck", "CadQuery · OCP"], planning: ["cadPlanning", "Claude"],
  building: ["cadBuilding", "CadQuery"], verifying: ["cadComparing", "OCP"], drawing: ["cadDrawing", "OCP · SVG"],
};

const stages: Partial<Record<string, [keyof Copy, Actor, string?]>> = {
  director_reply: ["directorReply", "director", "Claude"], prepare_sketch: ["prepareSketch", "cad"],
  read_sketch: ["inspectSketch", "cad", "Claude"], receive_sketch: ["receiveSketch", "cad", "Claude"],
  answer_sketch: ["answerSketch", "cad", "Claude"],
  interpret_edit: ["interpretEdit", "cad", "Claude"], plan_variant: ["planVariant", "cad", "Claude"],
  build_variant: ["buildVariant", "cad", "CadQuery"], verify_variant: ["verifyVariant", "cad", "OCP"],
  draw_variant: ["drawVariant", "cad", "OCP · SVG"], test_holdout: ["testHoldout", "rules"],
  plan_grasps: ["planGrasps", "simulator"], run_original: ["runOriginal", "simulator", "MuJoCo"],
  check_capacity: ["checkCapacity", "rules"],
  run_validation: ["runValidation", "simulator", "MuJoCo"], replay_export: ["replayExport", "simulator", "MuJoCo"],
  propose_grip: ["analyzeGrip", "director", "Claude"],
  calculate_points: ["calculatePoints", "system"], verify_evidence: ["verifyEvidence", "system", "SQLite"],
};

function toolLabel(name: unknown, copy: Copy) {
  if (name === "submit_result") return copy.resultCheck;
  if (name === "evaluate_hypothesis") return copy.evaluateHypothesis;
  return copy.operation;
}

function finishTool(step: Step, record: { status?: string; duration_ms?: number }, timestamp?: number) {
  step.outcome = record.status === "failed" ? "failed" : "completed";
  if (typeof record.duration_ms === "number") step.duration = record.duration_ms;
  else if (timestamp != null && step.started != null) step.duration = timestamp - step.started;
}

function cadDetails(diagnostic: unknown, copy: Copy): string[] | undefined {
  if (Array.isArray(diagnostic)) {
    return [...new Set(diagnostic.map(({ reason, field_label, field_id, expected_mm, actual_mm, expected, observed }) => {
      const before = expected_mm ?? expected, after = actual_mm ?? observed;
      const label = geometryReason(reason === "measurement-difference" && after == null ? "measure-unverified" : reason, copy);
      const field = typeof field_label === "string" ? displayExplanation(field_label)
        : typeof field_id === "string" ? displayExplanation(field_id.replace(/[_-]/g, " ").replace(/^./, c => c.toUpperCase())) : "";
      const measured = typeof before !== "number" ? undefined
        : typeof after === "number" ? `${before} → ${after} mm` : `${copy.expected} ${before} mm`;
      return [field, label, measured].filter(Boolean).join(" · ");
    }))];
  }
  const distance = (diagnostic as { distance_mm?: number } | null)?.distance_mm;
  if (typeof distance === "number") return [`${copy.measuredDifference} · ${distance.toFixed(2)} mm`];
}

function stepFor(seq: number, event: BaseEvent, copy: Copy): Step | undefined {
  const cadStage = custom(event, "cad.stage")?.stage as string | undefined;
  const role = custom(event, "workflow.handoff")?.role;
  if (cadStage === "assigned" || role === "cad" || role === "reglas") {
    return { seq, kind: "handoff", label: copy.directorAssignedTo,
      actor: role === "reglas" ? "rules" : "cad" };
  }
  const cad = cadStage && cadStages[cadStage];
  if (cad) return { seq, kind: "stage", label: copy[cad[0]], actor: "cad", engine: cad[1] };
  const stage = custom(event, "workflow.stage")?.stage as string | undefined;
  const operation = stage && stages[stage];
  if (operation) return { seq, kind: "stage", label: copy[operation[0]], actor: operation[1], engine: operation[2] };

  const attempt = custom(event, "cad.attempt");
  if (attempt) return { seq, kind: "check", label: `${copy.cadAttempt} ${attempt.attempt}${attempt.limit ? `/${attempt.limit}` : ""}`, actor: "cad",
    outcome: attempt.status === "passed" ? "completed" : "inconclusive", detail: cadDetails(attempt.diagnostic, copy) };

  const progress = custom(event, "job.progress");
  if (progress) return { seq, kind: "stage", label: progress.message === "Measuring original geometry"
    ? copy.geometryCheck : copy.workerStatus };

  const memory = custom(event, "memory.consulted");
  if (memory) return { seq, kind: "evidence", label: "Semvec",
    memoryTokens: memory.estimated_input_tokens };

  const rules = custom(event, "rules.analyzing");
  if (rules) return { seq, kind: "stage", label: copy.analyzeRules, actor: "rules",
    detail: [`${copy.historyExamples} · ${rules.program_count}`] };

  const recovery = custom(event, "rules.recovery_checked");
  if (recovery) return { seq, kind: "check", label: copy.checkRecovery, actor: "rules", engine: copy.rulesAgent,
    outcome: recovery.matched ? "completed" : "inconclusive",
    detail: [recovery.source_kind === "plant_procedure" ? copy.plantProcedure
      : recovery.matched ? copy.demoValidation : copy.noMatchingGripProcedure] };

  const scenario = custom(event, "simulation.progress") ?? custom(event, "release.replaying");
  if (scenario?.scenario_id) return { seq, kind: "scenario", label: scenarioLabel(scenario.scenario_id, copy), actor: "simulator",
    outcome: scenario.status === "failed" ? "failed" : scenario.status === "inconclusive" ? "inconclusive" : "completed",
    detail: scenario.reason ? [simulationReason(scenario.reason, copy)] : undefined };

  const original = custom(event, "reference.simulated")?.results?.[0];
  if (original) return { seq, kind: "output", label: copy.originalSimulation, actor: "simulator",
    detail: original.pad_gaps_mm ? [copy.bilateralContact] : undefined };

  const drawing = custom(event, "drawing.ready");
  if (drawing) return { seq, kind: "output", label: copy.reviewReady, actor: "cad" };
  const variant = custom(event, "variant.ready");
  if (typeof variant?.label === "string") return { seq, kind: "output", label: copy.draftSaved, actor: "cad",
    detail: [`${dimensionLabel(variant.label)} · ${variant.before_mm} → ${variant.after_mm} mm`] };
  const geometry = custom(event, "cad.reconstructed");
  const cadProposal = typeof geometry?.cad_proposal === "string" ? geometry.cad_proposal : undefined;
  if (geometry) {
    return { seq, kind: "output", label: geometry.passed ? copy.geometryVerified : copy.reconstruction,
      actor: "cad", cadProposal, outcome: geometry.passed === false ? "inconclusive" : undefined };
  }
  const candidate = custom(event, "candidate.ready");
  if (candidate && Array.isArray(candidate.points)) return { seq, kind: "output", label: copy.candidate,
    detail: [`${copy.point} · ${candidate.points.length}`] };
  const pending = custom(event, "candidate.pending");
  if (pending && Array.isArray(pending.points)) return { seq, kind: "output", label: copy.pendingPoints,
    detail: [`${copy.point} · ${pending.points.length}`] };
}

export function chatActivity(events: SessionEvent[], copy: Copy) {
  const jobs = new Map<string, Activity>();
  const entries = new Map<number, Activity>();
  const tools = new Map<string, Step>();
  for (const { seq, event } of events) {
    const id = (event.metadata as { jobId?: string } | undefined)?.jobId;
    const queued = custom(event, "job.queued");
    const step = stepFor(seq, event, copy);
    if (!id) {
      if (step && step.kind !== "output") entries.set(seq, { seq, state: "completed", actor: step.actor ?? "system", steps: [step] });
      continue;
    }

    let activity = jobs.get(id);
    if (!activity) {
      activity = { id, seq, operation: queued?.operation, actor: actorFor(queued?.operation), state: "queued", steps: [] };
      jobs.set(id, activity);
    }
    const state = activity;
    if (custom(event, "chat.message") || custom(event, "editing.decided")?.decision === "finish") state.seq = seq;
    const drawing = custom(event, "drawing.ready");
    if (drawing) state.drawingRevision = drawing.revision_id;
    if (step) {
      if (state.operation !== "edit_parameter" || !custom(event, "drawing.ready")) state.steps.push(step);
      if (step.actor && (state.operation === "chat" || step.kind === "handoff")) state.actor = step.actor;
    }
    const stage = custom(event, "workflow.stage")?.stage;
    if (stage === "prepare_sketch" || stage === "read_sketch" || stage === "receive_sketch") state.action = "read_sketch";
    if (stage === "answer_sketch") state.action = stage;
    if (custom(event, "candidate.pending")?.evidence_revision_id) state.capacityBlocked = true;
    const reconstruction = custom(event, "cad.reconstructed");
    if (reconstruction?.passed === false) state.cadBlocked = { stopReason: reconstruction.stop_reason };
    if (custom(event, "chat.reply")?.clarification) state.awaitingClarification = true;

    if (event.type === "RUN_STARTED") {
      if (state.state === "failed") state.steps.push({ seq, kind: "stage", label: copy.retry });
      state.state = "running";
      state.started = event.timestamp;
      state.runStartSeq = seq;
      state.ended = undefined;
      state.error = undefined;
      state.progress = undefined;
      state.capacityBlocked = undefined;
      state.cadBlocked = undefined;
      state.awaitingClarification = undefined;
      state.followUp = undefined;
    } else if (event.type === "RUN_FINISHED" || event.type === "RUN_ERROR") {
      const { code, message } = event as BaseEvent & { code?: string; message?: string };
      state.state = event.type === "RUN_FINISHED" ? "completed"
        : code === "cancelled" || code === "superseded" ? code : "failed";
      state.ended = event.timestamp;
      if (state.operation === "validate_batch") {
        state.error = validationInterruption({ type: event.type, code, message }, copy);
      } else if (state.state === "failed" && message) {
        // Earlier CAD jobs published clarification questions as RUN_ERROR messages.
        if (state.operation === "edit_parameter" && message.includes("?")) {
          state.followUp = displayExplanation(message);
        } else {
          state.error = operationError(message, copy, state.operation);
        }
      }
      for (const tool of state.steps) if (tool.outcome === "running") tool.outcome = "interrupted";
    }
    const cancel = custom(event, "job.cancel");
    if (cancel) state.state = cancel.state === "cancelled" ? "cancelled" : "cancelling";

    const pulse = custom(event, "simulation.progress") ?? custom(event, "release.replaying");
    if (pulse) state.progress = { finished: pulse.finished, passed: pulse.passed };

    const report = custom(event, "simulation.completed");
    if (Array.isArray(report?.results)) {
      state.progress = { finished: report.results.length,
        passed: report.results.filter((result: { status: string }) => result.status === "passed").length };
    }

    const tool = custom(event, "tool.status");
    const signal = event as BaseEvent & { toolCallId?: string; toolCallName?: string };
    const callId = tool?.call_id ?? signal.toolCallId;
    const key = callId && `${id}:${callId}`;
    if (event.type === "TOOL_CALL_START") {
      const call: Step = { seq, kind: "tool", label: toolLabel(signal.toolCallName, copy),
        outcome: "running", started: event.timestamp };
      state.steps.push(call);
      if (key) tools.set(key, call);
    } else if (tool) {
      const call = (key && tools.get(key)) || { seq, kind: "tool", label: toolLabel(tool.name, copy) };
      if (!key || !tools.has(key)) state.steps.push(call);
      finishTool(call, tool, event.timestamp);
    }
  }
  const approvedDrawings = previouslyApprovedDrawings(events);
  for (const activity of jobs.values()) {
    if (activity.operation === "build_step_original" &&
        (!activity.drawingRevision || !approvedDrawings.has(activity.drawingRevision))) continue;
    if (activity.state === "completed" && !activity.steps.length && !activity.progress) continue;
    entries.set(activity.seq, activity);
  }
  return entries;
}
