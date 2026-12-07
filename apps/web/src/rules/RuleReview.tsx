import { useRef, useState } from "react";
import { command } from "../api/session";
import { contextLabel, displayExplanation, fieldLabel, frameLabel } from "../i18n/labels";
import type { Copy } from "../i18n/text";
import { formula, type Expr } from "./formula";

type Assessment = { program_id: string; expected_mm: number; observed_mm: number; passed: boolean };
export type RuleProposal = {
  review_id: string; artifact_id: string; variant_revision: string;
  entries: { rule: { rule_id: string; rule_revision: string; target: string; frame: string;
    expr: Expr; contexts: string[]; explanation: string }; train: Assessment[]; holdout: Assessment[] }[];
};

export function RuleReview({ proposal, copy, session, reviewed }: {
  proposal: RuleProposal; copy: Copy; session: string; reviewed: boolean;
}) {
  const [decisions, setDecisions] = useState<Record<string, "accept" | "reject">>({});
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const requestId = useRef(crypto.randomUUID());

  async function submit() {
    setBusy(true);
    setError(false);
    try {
      await command(session, "review_rules", {
        artifact_id: proposal.artifact_id, review_id: proposal.review_id,
        decisions: proposal.entries.map(({ rule }) => ({
          rule_id: rule.rule_id, rule_revision: rule.rule_revision,
          status: decisions[rule.rule_id], reason: reasons[rule.rule_id] ?? "",
        })),
      }, proposal.variant_revision, requestId.current);
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  return <section className="card rule-review">
    <strong>{copy.ruleReview}</strong>
    {reviewed ? <p>{copy.rulesReviewed}</p> : proposal.entries.map(({ rule, train, holdout }) => {
      const key = rule.rule_id;
      return <div key={key} className="rule-row">
        <b>{fieldLabel(rule.target, copy)} · {frameLabel(rule.frame, copy)}</b>
        <p><code>{formula(rule.expr, copy)}</code></p>
        <p>{displayExplanation(rule.explanation)}</p>
        {rule.contexts.length > 0 && <p>{rule.contexts.map((context) => contextLabel(context, copy)).join(", ")}</p>}
        <details>
          <summary>{copy.training} {train.filter(({ passed }) => passed).length}/{train.length} ·
            {" "}{copy.holdout} {holdout.filter(({ passed }) => passed).length}/{holdout.length}</summary>
          {[...train, ...holdout].map((row, index) => <p key={row.program_id}>
            {row.passed ? "✓" : "×"} {copy.historicalExample} {index + 1} · {row.expected_mm} / {row.observed_mm} mm
          </p>)}
        </details>
        <div className="actions">
          {(["accept", "reject"] as const).map((value) => <button className="btn" key={value} type="button" disabled={busy}
            aria-pressed={decisions[key] === value} onClick={() => {
              setDecisions({ ...decisions, [key]: value });
              requestId.current = crypto.randomUUID();
            }}>{copy[value]}</button>)}
        </div>
        <label>{copy.observation}<textarea value={reasons[key] ?? ""} onChange={(event) => {
          setReasons({ ...reasons, [key]: event.target.value });
          requestId.current = crypto.randomUUID();
        }} /></label>
      </div>;
    })}
    {!reviewed && <button className="btn navy" type="button"
      disabled={busy || proposal.entries.some(({ rule }) => !decisions[rule.rule_id])}
      onClick={() => void submit()}>{copy.submitRules}</button>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
