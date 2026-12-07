import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { ApiError, command, post, request, type Locale, type ProgramSelection, type Robot, type Snapshot } from "./api/session";
import type { EvidenceTarget } from "./evidence/PointGraph";
import type { MarkedDrawing } from "./drawing/DrawingView";
import { ChatPanel } from "./components/ChatPanel";
import { Workspace } from "./components/Workspace";
import { text } from "./i18n/text";
import { validationHistory } from "./simulation/validation";
import { currentVariant, custom, initialState, latestAttachment, sessionReducer } from "./state/sessionReducer";

type SelectionUpdate = { selection: ProgramSelection; seq: number };

export function App() {
  const [locale, setLocale] = useState<Locale>("en");
  const [activePane, setActivePane] = useState<"chat" | "workspace">("chat");
  const sourceInput = useRef<HTMLInputElement>(null);
  const [robots, setRobots] = useState<Robot[]>([]);
  const [cellVersion, setCellVersion] = useState<string>();
  const [session, setSession] = useState<string | null>(null);
  const [connectionAttempt, setConnectionAttempt] = useState(0);
  const [savingSelection, setSavingSelection] = useState<ProgramSelection | null>(null);
  const [savedSelection, setSavedSelection] = useState<SelectionUpdate | null>(null);
  const [error, setError] = useState(false);
  const [sketchFocus, setSketchFocus] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<{ target: EvidenceTarget; attachmentId?: string } | null>(null);
  const [simulation, setSimulation] = useState<{ id: string; attachmentId?: string }>();
  const [markedDrawing, setMarkedDrawing] = useState<(MarkedDrawing & {
    attachmentId?: string; workingRevision: string | null;
  }) | null>(null);
  const [state, dispatch] = useReducer(sessionReducer, initialState);
  const copy = text[locale];
  const validation = useMemo(() => validationHistory(state.events), [state.events]);

  useEffect(() => {
    document.documentElement.lang = locale;
    document.title = `AI Impact Network · ${text[locale].title}`;
  }, [locale]);
  useEffect(() => {
    let active = true;
    let stream: EventSource | undefined;

    async function connect() {
      const { robots, cell_version } = await request<{ robots: Robot[]; cell_version: string }>("/catalog");
      if (!active) return;

      const id = sessionStorage.getItem("teachless-session");
      let snapshot: Snapshot | undefined;
      if (id) {
        try {
          snapshot = await request<Snapshot>(`/sessions/${id}`);
        } catch (error) {
          if (!(error instanceof ApiError) || error.status !== 404) throw error;
          if (!active) return;
          sessionStorage.removeItem("teachless-session");
        }
      }
      if (!snapshot) {
        if (!active) return;
        const robot = robots.find((item) => item.programs.length > 0);
        const program = robot?.programs[0];
        if (!robot || !program) throw new Error("No default sequence in the catalog");
        const created = await post<{ session_id: string }>("/sessions", {
          robot_id: robot.id, program_id: program.id, locale: "en",
        });
        if (!active) return;
        sessionStorage.setItem("teachless-session", created.session_id);
        snapshot = await request<Snapshot>(`/sessions/${created.session_id}`);
      }

      if (!active) return;
      setRobots(robots);
      setCellVersion(cell_version);
      setSession(snapshot.session_id);
      dispatch({ snapshot });
      setLocale(snapshot.context.locale);
      stream = new EventSource(`/api/v1/sessions/${snapshot.session_id}/events?after=${snapshot.last_seq}`);
      stream.onmessage = (message) => dispatch({
        seq: Number(message.lastEventId), event: JSON.parse(message.data),
      });
    }

    void connect().catch(() => { if (active) setError(true); });
    return () => { active = false; stream?.close(); };
  }, [connectionAttempt]);

  async function changeLocale(next: Locale) {
    setLocale(next);
    if (session) {
      try { await command(session, "locale", { locale: next }, null); }
      catch { setError(true); }
    }
  }

  async function changeSelection(selection: ProgramSelection) {
    if (!session) return;
    setError(false);
    setSavingSelection(selection);
    try {
      setSavedSelection(await command<SelectionUpdate>(session, "select_program", selection, null));
    } catch {
      setError(true);
    } finally {
      setSavingSelection(null);
    }
  }

  const context = state.snapshot?.context;
  let latestSelection: ProgramSelection | undefined = context;
  let revision = state.snapshot?.active_revision ?? null;
  for (const { event } of state.events.filter(({ seq }) => seq > (state.snapshot?.last_seq ?? 0))) {
    const accepted = custom(event, "review.decided");
    if (accepted?.decision === "accept") revision = accepted.revision_id;
    const updated = custom(event, "session.selection");
    if (updated) latestSelection = updated as ProgramSelection;
  }
  const attachment = latestAttachment(state.events);
  const variant = currentVariant(state.events, attachment?.artifact_id, revision);
  const workingRevision = variant?.revision_id ?? revision;
  const activeMark = markedDrawing && markedDrawing.attachmentId === attachment?.artifact_id &&
    (markedDrawing.workingRevision === workingRevision || markedDrawing.drawing.revision_id === workingRevision) ? markedDrawing : null;
  function inspectSimulation(id?: string) {
    setSimulation(id ? { id, attachmentId: attachment?.artifact_id } : undefined);
    if (id) {
      setEvidence(null);
      setActivePane("workspace");
    }
  }
  const selection = savingSelection ?? (savedSelection && savedSelection.seq > state.lastSeq
    ? savedSelection.selection : latestSelection);
  const sequences = robots.find((item) => item.id === selection?.robot_id)?.programs ?? [];

  function changeRobot(robotId: string) {
    const next = robots.find((item) => item.id === robotId);
    if (!next?.programs.length) return;
    const label = sequences.find((item) => item.id === selection?.program_id)?.label;
    const sequence = next.programs.find((item) => item.label === label) ?? next.programs[0];
    void changeSelection({ robot_id: next.id, program_id: sequence.id });
  }

  return <>
    <header className="top">
      <div className="wrap hdr app-header">
        <div className="product-brand">
          <a className="logo" href="/"><img src="/brand/logo-hell.png" width="1000" height="234" alt="AI Impact Network" /></a>
          <h1>{copy.title}</h1>
          <a className="btn sm" href="/">{copy.overview}</a>
        </div>
        {context && selection && <div className="selection">
          <label>{copy.arm}
            <select className="inp" aria-label={copy.arm} value={selection.robot_id}
              onChange={(event) => changeRobot(event.target.value)} disabled={!robots.length || !!savingSelection}>
              {robots.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
            </select>
          </label>
          <label>{copy.sequence}
            <select className="inp" aria-label={copy.sequence} value={selection.program_id} disabled={!sequences.length || !!savingSelection}
              onChange={(event) => void changeSelection({ robot_id: selection.robot_id, program_id: event.target.value })}>
              {sequences.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
            </select>
          </label>
        </div>}
        <div className="lang" role="group" aria-label={copy.language}>
          <button type="button" lang="en" aria-label="English" aria-pressed={locale === "en"}
            disabled={!session} onClick={() => void changeLocale("en")}>EN</button>
          <button type="button" lang="de" aria-label="Deutsch" aria-pressed={locale === "de"}
            disabled={!session} onClick={() => void changeLocale("de")}>DE</button>
        </div>
      </div>
    </header>
    {context && error && <p className="error" role="alert">{copy.actionError}</p>}
    {session && context ? <main className="workbench" data-pane={activePane}>
      <nav className="pane-switch" aria-label={copy.panes}>
        <button type="button" className="btn sm" aria-controls="chat-pane"
          aria-pressed={activePane === "chat"} onClick={() => setActivePane("chat")}>{copy.chat}</button>
        <button type="button" className="btn sm" aria-controls="workspace-pane"
          aria-pressed={activePane === "workspace"} onClick={() => setActivePane("workspace")}>{copy.workspace}</button>
      </nav>
      <ChatPanel copy={copy} locale={locale} session={session} events={state.events} revision={revision} attachment={attachment} onSketchFocus={setSketchFocus}
        variantRevision={variant?.revision_id} validation={validation} inspectSimulation={inspectSimulation} sourceInput={sourceInput}
        onEvidence={(target) => {
          setEvidence({ target, attachmentId: attachment?.artifact_id });
          setActivePane("workspace");
        }}
        marked={activeMark} onChooseDimension={(dimension) => setMarkedDrawing((current) => current && {
          ...current, mark: { kind: "dimension", dimension },
        })} onClearMark={() => setMarkedDrawing(null)} />
      <Workspace key={attachment?.artifact_id ?? "empty"} copy={copy} locale={locale} session={session} attachment={attachment} events={state.events} sketchFocus={sketchFocus} revision={revision}
        variant={variant} validation={validation} cellVersion={cellVersion} selectedBatch={simulation?.attachmentId === attachment?.artifact_id ? simulation?.id : undefined}
        inspectSimulation={inspectSimulation} attachSource={() => sourceInput.current?.click()}
        evidence={evidence?.attachmentId === attachment?.artifact_id ? evidence?.target ?? null : null} closeEvidence={() => setEvidence(null)}
        marked={activeMark} onMark={(drawing) => setMarkedDrawing({
          ...drawing, workingRevision, attachmentId: attachment?.artifact_id,
        })} />
    </main> : <main className="startup">
      {error ? <>
        <p role="alert">{copy.actionError}</p>
        <button className="btn" type="button" onClick={() => {
          setError(false);
          setConnectionAttempt((attempt) => attempt + 1);
        }}>{copy.retry}</button>
      </> : <p role="status">{copy.connect}</p>}
    </main>}
  </>;
}
