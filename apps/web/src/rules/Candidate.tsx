import { useState } from "react";
import { command } from "../api/session";
import type { Copy } from "../i18n/text";

export type Point = { point_id: string; xyz_mm: [number, number, number]; frame_id: string };
export type Candidate = { revision_id: string; artifact_id: string; geometry_revision: string; points: Point[] };
export type Pending = { rule_set_id: string; revision_id: string; points: {
  point_id: string; target?: string; reason: string; detail?: string; scenarios?: string[];
}[] };

export function CandidateView({ copy, candidate, select }: {
  copy: Copy; candidate: Candidate; select?: (point: Point) => void;
}) {
  return <section className="card">
    <strong>{copy.candidate}</strong>
    <ul className="points">
      {candidate.points.map((point) => <li key={point.point_id}>
        {select ? <button onClick={() => select(point)}>{point.point_id}</button> : <b>{point.point_id}</b>}
        {" "}<span>{point.frame_id} · {point.xyz_mm.map((v) => Number(v.toFixed(2))).join(", ")} mm</span>
      </li>)}
    </ul>
  </section>;
}

export function PendingRules({ value, session, copy }: { value: Pending; session: string; copy: Copy }) {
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
    <strong>{copy.pendingPoints}</strong>
    {value.points.map((point) => <p key={point.point_id}>{point.point_id} ·
      {" "}{point.detail ?? point.reason.replaceAll("_", " ")} {point.scenarios?.join(", ")}</p>)}
    {value.points.some((p) => p.target) && <form className="rule-review"
      onSubmit={(event) => { event.preventDefault(); void submit(); }}>
      <label>{copy.point}<select value={target} onChange={(event) => setTarget(event.target.value)}>
        {value.points.filter((p) => p.target).map((p) => <option key={p.target} value={p.target}>{p.target}</option>)}
      </select></label>
      <label>{copy.newValue}<input type="number" step="any" value={amount} required
        onChange={(event) => setAmount(event.target.value)} /></label>
      <label>{copy.observation}<textarea value={reason} required onChange={(event) => setReason(event.target.value)} /></label>
      <button type="submit" className="primary" disabled={working || !reason.trim()}>{copy.saveRule}</button>
    </form>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
