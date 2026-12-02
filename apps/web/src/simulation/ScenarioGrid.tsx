import { lazy, Suspense, useState } from "react";
import { command } from "../api/session";
import { componentLabel, movementLabel, scenarioLabel, simulationReason } from "../i18n/labels";
import type { Copy } from "../i18n/text";

const RobotPlayback = lazy(() => import("../viewer/RobotPlayback").then(({ RobotPlayback }) => ({ default: RobotPlayback })));

export type Result = {
  scenario_id: string; status: "passed" | "failed" | "inconclusive"; trajectory: string;
  diagnostic?: { reason: string; step: string; time: number; geometries?: string[] };
  grasp?: { width_mm: number } | null;
};
export type Batch = {
  artifact_id: string; batch_id: string; program_revision: string; geometry_revision: string;
  results: Result[];
  proposal?: { transfer_height_mm: number; reason: string } | null;
};

const IDS = ["A-base0", "A-base90", "A-left", "A-right", "B-base0", "B-base90", "B-left", "B-right"];

export function ScenarioGrid({ batch, session, copy, progress, originalResults }: {
  originalResults?: Result[]; batch?: Batch; session: string; copy: Copy; progress?: { finished: number; passed: number };
}) {
  const [selectedId, setSelectedId] = useState<string>();
  const results = originalResults ?? batch?.results ?? [];
  const firstOriginal = originalResults?.find((result) => result.status === "passed") ?? originalResults?.[0];
  const detail = results.find((result) => result.scenario_id === selectedId) ?? firstOriginal;
  const title = originalResults ? copy.originalSimulation : copy.scenarios;
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const components = detail?.diagnostic?.geometries?.map((geometry) => componentLabel(geometry, copy)).filter(Boolean);
  const passed = results.length ? results.filter((result) => result.status === "passed").length : progress?.passed ?? 0;
  async function correct(decision: string) {
    if (!batch) return;
    setBusy(true);
    setError(false);
    try {
      await command(session, "correct_simulation", { artifact_id: batch.artifact_id, decision, comment },
        batch.geometry_revision);
      setComment("");
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  return <section className="simulation-grid" aria-label={title}>
    <strong>{title} · {passed}/8</strong>
    <div className="scenario-cards">
      {IDS.map((id) => {
        const card = results.find((r) => r.scenario_id === id);
        return <button type="button" className="scenario-card" key={id} disabled={!card}
          aria-pressed={detail?.scenario_id === id} onClick={() => card && setSelectedId(id)}>
          <b>{scenarioLabel(id, copy)}</b>
          {card && <span className={`scenario-icon ${card.status}`}>
            {card.status === "passed" ? "✓" : card.status === "failed" ? "×" : "?"}
          </span>}
          <span>{card?.diagnostic ? `${[movementLabel(card.diagnostic.step, copy), simulationReason(card.diagnostic.reason, copy)].filter(Boolean).join(" · ")}`
            : card ? copy.complete : copy.working}</span>
        </button>;
      })}
    </div>
    {detail && <div>
      <p>{scenarioLabel(detail.scenario_id, copy)}{components?.length ? ` · ${components.join(" / ")}` : ""}</p>
      {detail.grasp && <p>{copy.graspWidth} · {Number(detail.grasp.width_mm.toFixed(2))} mm</p>}
      <Suspense fallback={<p>{copy.connect}</p>}>
        <RobotPlayback key={detail.trajectory} session={session} artifactId={detail.trajectory} copy={copy}
          initialTime={selectedId ? detail.diagnostic?.time : 0} />
      </Suspense>
    </div>}
    {batch?.proposal && <section className="card rule-review">
      <strong>{copy.proposedCorrection}</strong>
      <p>{copy.raiseTransfer} · {batch.proposal.transfer_height_mm} mm</p>
      <label>{copy.observation}<textarea value={comment} onChange={(event) => setComment(event.target.value)} /></label>
      <div className="actions">
        <button className="primary" onClick={() => void correct("accept")} disabled={busy}>{copy.acceptCorrection}</button>
        <button onClick={() => void correct("comment")} disabled={busy || !comment.trim()}>{copy.comment}</button>
      </div>
      {error && <span role="alert">{copy.actionError}</span>}
    </section>}
  </section>;
}
