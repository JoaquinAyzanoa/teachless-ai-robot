import { useState } from "react";
import { command, type SessionEvent } from "../api/session";
import type { Copy } from "../i18n/text";
import { PartViewer } from "./PartViewer";
import type { MeshData } from "./mesh";

type Support = "base0" | "left" | "right";
type Faces = [string, string];
type Pair = { faces: Faces; width_mm: number };
type Proposal = { support: Support; support_faces: string[]; pairs: Pair[] };

export type GraspBinding = {
  artifact_id: string;
  source_id: string;
  revision_id: string;
  proposals?: Proposal[];
};
export type ConfirmedGrasp = {
  artifact_id: string; mesh_id: string; support: Support; grasp_faces: Faces; grasp: Pair;
};

const empty: Faces = ["", ""];
const colors = ["#1a6ff0", "#00adc8"];
const supports = { base0: "base", left: "leftSide", right: "rightSide" } as const;

export function GraspReview({ binding, confirmed, model, copy, session, revision, events }: {
  binding: GraspBinding; confirmed?: ConfirmedGrasp; model: MeshData; copy: Copy; session: string;
  revision: string | null; events: SessionEvent[];
}) {
  const options = binding.proposals ?? [];
  const initial = options.find((option) => option.support === confirmed?.support)
    ?? options.find((option) => option.pairs.length) ?? options[0];
  const [support, setSupport] = useState(initial?.support);
  const [selected, setSelected] = useState<Faces>(confirmed?.grasp_faces ?? initial?.pairs[0]?.faces ?? empty);
  const [active, setActive] = useState<0 | 1>(0);
  const [inspect, setInspect] = useState<{ face: string }>();
  const [notice, setNotice] = useState("");
  const [jobId, setJobId] = useState<string>();
  const [submitting, setSubmitting] = useState(false);
  const latest = [...events].reverse().find(({ event }) =>
    jobId && (event.metadata as { jobId?: string } | undefined)?.jobId === jobId &&
    ["RUN_FINISHED", "RUN_ERROR"].includes(event.type));
  const pending = submitting || Boolean(jobId && !latest);
  const proposal = options.find((option) => option.support === support);
  const available = [...new Set(proposal?.pairs.flatMap(({ faces }) => faces))];
  const pair = proposal?.pairs.find(({ faces }) => faces.every((face) => selected.includes(face)));
  const highlights = [
    ...(proposal?.support_faces ?? []).map((face) => ({ face, color: "#0f8a5f" })),
    ...selected.flatMap((face, index) => face ? [{ face, color: colors[index] }] : []),
  ];

  function pick(face: string, slot: 0 | 1) {
    if (pending) return;
    if (face && !available.includes(face)) {
      setNotice(copy.invalidGraspFace);
      return;
    }
    if (face && face === selected[1 - slot]) {
      setNotice(copy.distinctGraspFaces);
      return;
    }
    const next: Faces = [...selected];
    next[slot] = face;
    setSelected(next);
    setActive(slot === 0 ? 1 : 0);
    setNotice("");
  }

  async function submit() {
    setNotice("");
    setSubmitting(true);
    try {
      const response = await command(session, "simulate_reference", {
        artifact_id: binding.artifact_id, mesh_revision: binding.revision_id,
        ...(binding.proposals && pair ? { support, grasp_faces: selected } : {}),
      }, revision);
      setJobId(response.job_id);
    } catch { setNotice(copy.actionError); }
    finally { setSubmitting(false); }
  }

  return <div className="grasp-review">
    <section className="card grasp-controls" aria-label={copy.graspFaces}>
      <div className="actions">
        {binding.proposals
          ? <label>{copy.support}<select value={support} disabled={pending} onChange={(event) => {
            const option = options.find((item) => item.support === event.target.value);
            if (!option) return;
            setSupport(option.support);
            setSelected(option.pairs[0]?.faces ?? empty);
            setActive(0);
            setNotice("");
          }}>
            {options.map((option) => <option key={option.support} value={option.support}>{copy[supports[option.support]]}</option>)}
          </select></label>
          : <button disabled={pending} onClick={() => void submit()}>{copy.findGraspFaces}</button>}
        {binding.proposals && <button className="primary" disabled={!pair || pending}
          onClick={() => void submit()}>{copy.confirmGraspFaces}</button>}
        {pair && <span>{copy.graspWidth} · {Number(pair.width_mm.toFixed(2))} mm</span>}
      </div>
      {available.length > 0 && <>
        <p>{active === 0 ? copy.pickFirstFace : copy.pickSecondFace}</p>
        <div className="actions">
          {([0, 1] as const).map((slot) => <div className="actions grasp-slot" key={slot}>
            <label>{slot === 0 ? copy.firstGraspFace : copy.secondGraspFace}
              <select value={selected[slot]} disabled={pending} onFocus={() => setActive(slot)}
                onChange={(event) => pick(event.target.value, slot)}>
                <option value="">{copy.select}</option>
                {available.map((face) => <option value={face} key={face}>
                  {copy.face} {model.faces.findIndex((surface) => surface.face_id === face) + 1}
                </option>)}
              </select>
            </label>
            <button type="button" className="grasp-inspect" style={{ borderColor: colors[slot] }}
              aria-label={slot === 0 ? copy.inspectFirstFace : copy.inspectSecondFace}
              disabled={!selected[slot]} onClick={() => setInspect({ face: selected[slot] })}>{copy.inspectFace}</button>
          </div>)}
        </div>
      </>}
      {binding.proposals && !available.length && <p role="status">{copy.noGraspPair}</p>}
      {available.length > 0 && selected.every(Boolean) && !pair && <p role="alert">{copy.invalidGraspPair}</p>}
      {pending && <p role="status">{copy.working}</p>}
      {(notice || latest?.event.type === "RUN_ERROR") && <p role="alert">{notice || copy.actionError}</p>}
    </section>
    <PartViewer data={model} copy={copy} highlights={highlights} inspect={inspect}
      onFace={(face) => { if (face) pick(face, active); }} />
  </div>;
}
