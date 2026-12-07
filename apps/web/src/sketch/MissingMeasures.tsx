import { useRef, useState } from "react";
import { command } from "../api/session";
import type { Copy } from "../i18n/text";
import type { Sketch } from "./SketchOverlay";

type Draft = { value: string; unit: string; through?: boolean };

export function MissingMeasures({ sketch, copy, session, revision, focus, answered }: {
  sketch: Sketch; copy: Copy; session: string; revision: string | null;
  focus: (field: string) => void; answered: boolean;
}) {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const commandId = useRef(crypto.randomUUID());
  const get = (field: string) => drafts[field] ?? { value: "", unit: "mm" };
  function update(field: string, value: Partial<Draft>) {
    setDrafts((existing) => ({ ...existing, [field]: { ...get(field), ...value } }));
    commandId.current = crypto.randomUUID();
  }
  async function submit() {
    setBusy(true);
    setError(false);
    try {
      const answers = Object.fromEntries(sketch.missing.map(({ field_id }) => {
        const draft = get(field_id);
        return [field_id, draft.through ? { kind: "through" }
          : { kind: "numeric", value: Number(draft.value), unit: draft.unit }];
      }));
      await command(session, "answer_fields", {
        artifact_id: sketch.artifact_id, review_id: sketch.review_id, answers,
      }, revision, commandId.current);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return <form className="card missing" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
    <strong>{sketch.clarifies ? copy.confirmSketchMeasures : copy.missingMeasures}</strong>
    {!answered && !sketch.clarifies && <p><b>{copy.cadAgent}</b> · {copy.sketchQuestion}</p>}
    {answered ? <p>{copy.measuresSaved}</p> : sketch.missing.map((field) => {
      const draft = get(field.field_id);
      return <fieldset key={field.field_id} onFocus={() => focus(field.field_id)}>
        <legend>{field.label}</legend>
        <div className="actions">
          <input type="number" step="any" min="0.000001" aria-label={field.label}
            required={!draft.through} disabled={draft.through} value={draft.value}
            onChange={(event) => update(field.field_id, { value: event.target.value })} />
          <select aria-label={copy.unit} value={draft.unit} disabled={draft.through}
            onChange={(event) => update(field.field_id, { unit: event.target.value })}>
            <option>mm</option><option>cm</option><option>in</option>
          </select>
          {field.allow_through && <label className="checkbox"><input type="checkbox" checked={!!draft.through}
            onChange={(event) => update(field.field_id, { through: event.target.checked })} />{copy.through}</label>}
        </div>
      </fieldset>;
    })}
    {!answered && <button className="btn navy" type="submit" disabled={busy}>{copy.send}</button>}
    {error && <span role="alert">{copy.actionError}</span>}
  </form>;
}
