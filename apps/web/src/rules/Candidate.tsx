import { useState } from "react";
import { command } from "../api/session";
import { fieldLabel, frameLabel, pointLabel, ruleReason, scenarioLabel } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { capabilityDetail, capabilityLabel, type CapabilityCheck } from "./capability";

export type Point = { point_id: string; xyz_mm: [number, number, number]; frame_id: string };
export type Candidate = { revision_id: string; artifact_id: string; geometry_revision: string; points: Point[] };
export type Pending = { rule_set_id: string; revision_id: string; evidence_revision_id?: string; points: {
  point_id: string; target?: string; reason: string; scenarios?: string[]; checks?: CapabilityCheck[];
}[] };

export function CandidateView({ copy, candidate, select }: {
  copy: Copy; candidate: Candidate; select?: (point: Point) => void;
}) {
  return <section className="card">
    <strong>{copy.candidate}</strong>
    <ul className="points">
      {candidate.points.map((point, index) => {
        const label = pointLabel(point.point_id, copy, index);
        return <li key={point.point_id}>
          {select ? <button className="btn" onClick={() => select(point)}>{label}</button> : <b>{label}</b>}
          {" "}<span>{frameLabel(point.frame_id, copy)} · {point.xyz_mm.map((v) => Number(v.toFixed(2))).join(", ")} mm</span>
        </li>;
      })}
    </ul>
  </section>;
}

export function PendingRules({ value, session, copy, inspect }: {
  value: Pending; session: string; copy: Copy; inspect: (revision: string, point: string) => void;
}) {
  const [target, setTarget] = useState(value.points.find((p) => p.target)?.target ?? "");
  const [reason, setReason] = useState("");
  const [amount, setAmount] = useState("");
  const [working, setWorking] = useState(false);
  const [error, setError] = useState(false);
  async function submit() {
    setWorking(true);
    setError(false);
    try {
      await command(session, "correct_rule", {
        rule_set_id: value.rule_set_id, reason,
        rule: {
          rule_id: `correction-${target}`, rule_revision: crypto.randomUUID(), target,
          frame: target === "grasp.x" ? "part" : "tray", unit: "mm", explanation: reason,
          expr: { op: "constant", value_mm: Number(amount) },
        },
      }, value.revision_id);
    } catch { setError(true); }
    finally { setWorking(false); }
  }
  return <section className="card rule-review">
    <strong>{value.evidence_revision_id ? copy.capacityBlocked : copy.pendingPoints}</strong>
    {value.points.map((point, index) => {
      const evidenceRevision = value.evidence_revision_id;
      if (!point.checks) return <p key={point.point_id}>{pointLabel(point.point_id, copy, index)} ·
        {" "}{ruleReason(point.reason, copy)}
        {point.scenarios?.length ? ` (${point.scenarios.map((scenario) => scenarioLabel(scenario, copy)).join(", ")})` : ""}</p>;
      const grouped = new Map<string, string[]>();
      for (const check of point.checks) {
        const label = `${capabilityLabel(check, copy)} · ${capabilityDetail(check, copy)}`;
        grouped.set(label, [...(grouped.get(label) ?? []), scenarioLabel(check.scenario_id, copy)]);
      }
      return <div key={point.point_id} className="rule-row">
        {[...grouped].map(([label, scenarios]) => <div key={label}>
          <strong>{label}</strong><p>{scenarios.join(" / ")}</p>
        </div>)}
        {evidenceRevision && <div><button className="btn" onClick={() => inspect(evidenceRevision, point.point_id)}>
          {copy.capacityEvidence} · {pointLabel(point.point_id, copy, index)}
        </button></div>}
      </div>;
    })}
    {value.points.some((p) => p.target) && <form className="rule-review"
      onSubmit={(event) => { event.preventDefault(); void submit(); }}>
      <label>{copy.point}<select value={target} onChange={(event) => setTarget(event.target.value)}>
        {value.points.flatMap(({ target }) => target ? <option key={target} value={target}>{fieldLabel(target, copy)}</option> : [])}
      </select></label>
      <label>{copy.newValue}<input type="number" step="any" value={amount} required
        onChange={(event) => setAmount(event.target.value)} /></label>
      <label>{copy.observation}<textarea value={reason} required onChange={(event) => setReason(event.target.value)} /></label>
      <button type="submit" className="btn navy" disabled={working || !reason.trim()}>{copy.saveRule}</button>
    </form>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
