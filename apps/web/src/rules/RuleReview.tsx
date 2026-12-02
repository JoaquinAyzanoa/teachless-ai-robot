import { useRef, useState } from "react";
import { command } from "../api/session";
import type { Copy } from "../i18n/text";

type Expr = { op: "constant"; value_mm: number } | { op: "field"; id: string }
  | { op: "scale"; factor: number; arg: Expr } | { op: "add" | "subtract"; left: Expr; right: Expr };
type Assessment = { program_id: string; expected_mm: number; observed_mm: number; passed: boolean };
export type RuleProposal = {
  review_id: string; artifact_id: string; variant_revision: string;
  entries: { rule: { rule_id: string; rule_revision: string; target: string; frame: string;
    expr: Expr; contexts: string[]; explanation: string }; train: Assessment[]; holdout: Assessment[] }[];
};

function formula(expression: Expr): string {
  switch (expression.op) {
    case "constant": return `${expression.value_mm} mm`;
    case "field": return expression.id;
    case "scale": return `${expression.factor} × (${formula(expression.arg)})`;
    default: return `(${formula(expression.left)} ${expression.op === "add" ? "+" : "−"} ${formula(expression.right)})`;
  }
}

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
        <b>{rule.target} · {rule.frame}</b>
        <p><code>{formula(rule.expr)}</code></p>
        <p>{rule.explanation}</p>
        {rule.contexts.length > 0 && <p>{rule.contexts.join(", ")}</p>}
        <details>
          <summary>{copy.training} {train.filter(({ passed }) => passed).length}/{train.length} ·
            {" "}{copy.holdout} {holdout.filter(({ passed }) => passed).length}/{holdout.length}</summary>
          {[...train, ...holdout].map((row) => <p key={row.program_id}>
            {row.passed ? "✓" : "×"} {row.program_id} · {row.expected_mm} / {row.observed_mm} mm
          </p>)}
        </details>
        <div className="actions">
          {(["accept", "reject"] as const).map((value) => <button key={value} type="button" disabled={busy}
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
    {!reviewed && <button className="primary" type="button"
      disabled={busy || proposal.entries.some(({ rule }) => !decisions[rule.rule_id])}
      onClick={() => void submit()}>{copy.submitRules}</button>}
    {error && <span role="alert">{copy.actionError}</span>}
  </section>;
}
