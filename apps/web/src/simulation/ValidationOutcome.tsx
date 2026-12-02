import { componentLabel, movementLabel, simulationReason } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import type { Batch, Diagnostic, Result } from "./validation";

type FailureGroup = {
  count: number;
  diagnostic?: Diagnostic | null;
  components: string[];
};

function limitViolation(diagnostic?: Diagnostic | null) {
  if (diagnostic?.distance_mm == null) return -Infinity;
  const limit = diagnostic.required_mm ?? 0;
  return diagnostic.reason === "collision" || diagnostic.reason === "insufficient clearance"
    ? limit - diagnostic.distance_mm : diagnostic.distance_mm - limit;
}

function groupFailures(results: Result[], copy: Copy) {
  const groups = new Map<string, FailureGroup>();
  for (const { status, diagnostic } of results) {
    if (status === "passed") continue;
    const components = diagnostic?.geometries?.flatMap((geometry) => componentLabel(geometry, copy) ?? []) ?? [];
    const key = JSON.stringify([status, diagnostic?.step, diagnostic?.reason, diagnostic?.required_mm, [...components].sort()]);
    const group = groups.get(key);
    if (group) {
      group.count += 1;
      if (limitViolation(diagnostic) > limitViolation(group.diagnostic)) group.diagnostic = diagnostic;
    } else {
      groups.set(key, { count: 1, diagnostic, components });
    }
  }
  return groups;
}

function explain({ diagnostic, components, count }: FailureGroup, format: Intl.NumberFormat, copy: Copy) {
  const affected = count === 1 ? copy.validationAffectedOne : copy.validationAffectedMany.replace("{count}", format.format(count));
  if (!diagnostic) return `${affected} · ${copy.validationNoDiagnostic}`;

  const { step, reason, distance_mm: distance, required_mm: limit } = diagnostic;
  const measurement = reason === "collision" && distance != null && distance < 0 && limit != null && limit <= 0
    ? copy.validationOverlap.replace("{distance}", format.format(-distance)).replace("{limit}", format.format(Math.abs(limit)))
    : [distance == null ? undefined : `${copy.measuredGap} ${format.format(distance)} mm`,
       limit == null ? undefined : `${copy.clearanceLimit} ${format.format(limit)} mm`].filter(Boolean).join(" · ");
  return [affected, movementLabel(step, copy), reason === "grasp contact missing" ? copy.validationUnstableGrip : simulationReason(reason, copy),
    components.join(" / "), measurement].filter(Boolean).join(" · ");
}

export function ValidationOutcome({ batch, copy, locale, showRecovery = true }: {
  batch: Batch; copy: Copy; locale: string; showRecovery?: boolean;
}) {
  const groups = groupFailures(batch.results, copy);
  if (!groups.size) return null;

  const failed = batch.results.some(({ status }) => status === "failed");
  const gripExhausted = batch.grip_profile === "gradual" && batch.results.some(({ status, diagnostic }) =>
    status === "failed" && (diagnostic?.step === "lower" || diagnostic?.step === "close"));
  const recoveryNote = gripExhausted ? copy.gripCorrectionExhausted : copy.noSimulationCorrection;
  const recommendation = failed && !batch.proposal && showRecovery && batch.agent_recommendation?.author === "agent"
    ? batch.agent_recommendation.actions.map((action) => action === "review_gripper_approach"
      ? copy.reviewGripperApproach : copy.reviewJawContact).join(" ") : undefined;
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
  return <div className="validation-outcome">
    <strong>{failed ? copy.validationBlocked : copy.validationInconclusive}</strong>
    <ul>{[...groups].map(([key, group]) => <li key={key}>{explain(group, format, copy)}</li>)}</ul>
    <p>{failed && !batch.proposal && showRecovery ? recoveryNote : copy.validationReleaseRequirement}</p>
    {recommendation && <p><b>{copy.agentRecommendation}</b> · {recommendation}</p>}
  </div>;
}
