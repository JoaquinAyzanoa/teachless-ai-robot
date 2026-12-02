import type { SessionEvent } from "../api/session";
import { componentLabel, movementLabel, simulationReason } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { custom } from "../state/sessionReducer";

export type Diagnostic = {
  reason: string; step: string; time: number; geometries?: string[];
  distance_mm?: number; required_mm?: number;
};

export type Result = {
  scenario_id: string; status: "passed" | "failed" | "inconclusive"; trajectory: string;
  diagnostic?: Diagnostic | null;
  grasp?: { width_mm: number } | null;
  pad_gaps_mm?: [number, number];
  apertures_mm?: { close?: number };
  yaw_deg?: number;
  centering?: { initial_angle_deg: number; residual_angle_deg: number; lateral_offset_mm: number };
};

type ProcedureSource = { kind: "demo_validation" | "plant_procedure" };

type Proposal = { reason: string } & (
  { transfer_height_mm: number; grip_profile?: never } |
  { grip_profile: "gradual"; grip_depth_mm: number; transfer_height_mm?: never; procedure?: { source: ProcedureSource } }
);

export type Batch = {
  artifact_id: string; batch_id: string; program_revision: string; geometry_revision: string;
  cell_version?: string; transfer_height_mm?: number | null; results: Result[]; scenario_ids?: string[];
  grip_profile?: "standard" | "gradual";
  proposal?: Proposal | null;
  agent_recommendation?: { author: "agent"; actions: ("review_gripper_approach" | "review_jaw_contact")[] };
};

export type SimulationProgress = { finished: number; passed: number; scenario_ids?: string[] };

export type Correction = {
  batch_id: string; decision: "accept" | "reject" | "comment" | "revalidate";
  comment: string; transfer_height_mm?: number | null;
  grip_profile?: "gradual" | null;
};

export type ValidationRun = { seq: number; number: number; batch: Batch; height?: number | null };
export type ValidationDecision = { run: ValidationRun; correction: Correction };

export function validationHistory(events: SessionEvent[]) {
  const runs: ValidationRun[] = [];
  const bySeq = new Map<number, ValidationRun>();
  const byId = new Map<string, ValidationRun>();
  const decisions = new Map<number, ValidationDecision>();
  const latestDecision = new Map<string, Correction>();
  const acceptedHeight = new Map<string, number>();
  for (const { seq, event } of events) {
    const batch = custom(event, "simulation.completed") as Batch | null;
    if (batch) {
      const run = { seq, number: runs.length + 1, batch,
        height: batch.transfer_height_mm === undefined ? acceptedHeight.get(batch.geometry_revision) : batch.transfer_height_mm };
      runs.push(run);
      bySeq.set(seq, run);
      byId.set(batch.batch_id, run);
    }
    const correction = custom(event, "simulation.correction") as Correction | null;
    const run = correction && byId.get(correction.batch_id);
    if (correction && run) {
      const height = correction.transfer_height_mm ?? run.batch.proposal?.transfer_height_mm;
      const decision = { ...correction, transfer_height_mm: height };
      decisions.set(seq, { run, correction: decision });
      latestDecision.set(correction.batch_id, decision);
      if (correction.decision === "accept" && height !== undefined) acceptedHeight.set(run.batch.geometry_revision, height);
    }
  }
  return { runs, bySeq, byId, decisions, latestDecision };
}

export function proposalDescription(proposal: Proposal, copy: Copy) {
  return proposal.grip_profile === "gradual"
    ? copy.adjustGrip.replace("{depth}", String(proposal.grip_depth_mm))
    : `${copy.raiseTransfer} · ${proposal.transfer_height_mm} mm`;
}

export function proposalSource(proposal: Proposal, copy: Copy) {
  if (proposal.grip_profile !== "gradual" || !proposal.procedure) return undefined;
  return proposal.procedure.source.kind === "plant_procedure" ? copy.plantProcedure : copy.demoValidation;
}

export function diagnosticSummary(diagnostic: Diagnostic, copy: Copy, locale: string) {
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
  const components = diagnostic.geometries?.map((geometry) => componentLabel(geometry, copy)).filter(Boolean);
  const distance = diagnostic.distance_mm == null ? undefined :
    `${copy.measuredGap} ${format.format(diagnostic.distance_mm)} mm`;
  const limit = diagnostic.required_mm == null ? undefined :
    `${copy.clearanceLimit} ${format.format(diagnostic.required_mm)} mm`;
  return [movementLabel(diagnostic.step, copy), simulationReason(diagnostic.reason, copy),
    components?.length ? components.join(" / ") : undefined, distance, limit].filter(Boolean).join(" · ");
}
