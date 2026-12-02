import { useEffect, useReducer, useState } from "react";
import { command, post, request, type Locale, type Robot, type Snapshot } from "./api/session";
import type { EvidenceTarget } from "./evidence/PointGraph";
import type { Dimension, Drawing } from "./drawing/DrawingView";
import { ChatPanel } from "./components/ChatPanel";
import { Workspace } from "./components/Workspace";
import { text } from "./i18n/text";
import { custom, initialState, latestAttachment, sessionReducer } from "./state/sessionReducer";

export function App() {
  const [locale, setLocale] = useState<Locale>("en");
  const [robots, setRobots] = useState<Robot[]>([]);
  const [robot, setRobot] = useState("");
  const [program, setProgram] = useState("");
  const [session, setSession] = useState<string | null>(() => sessionStorage.getItem("teachless-session"));
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState(false);
  const [sketchFocus, setSketchFocus] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<EvidenceTarget | null>(null);
  const [dimension, setDimension] = useState<{ dimension: Dimension; drawing: Drawing } | null>(null);
  const [state, dispatch] = useReducer(sessionReducer, initialState);
  const copy = text[locale];

  useEffect(() => { document.documentElement.lang = locale; }, [locale]);
  useEffect(() => {
    request<{ robots: Robot[] }>("/catalog").then((value) => setRobots(value.robots), () => setError(true));
  }, []);
  useEffect(() => {
    if (!session) return;
    let active = true;
    let stream: EventSource | undefined;
    request<Snapshot>(`/sessions/${session}`).then((snapshot) => {
      if (!active) return;
      dispatch({ snapshot });
      setLocale(snapshot.context.locale);
      stream = new EventSource(`/api/v1/sessions/${session}/events?after=${snapshot.last_seq}`);
      stream.onmessage = (message) => dispatch({
        seq: Number(message.lastEventId), event: JSON.parse(message.data),
      });
    }).catch(() => {
      if (!active) return;
      sessionStorage.removeItem("teachless-session");
      setSession(null);
      setError(true);
    });
    return () => { active = false; stream?.close(); };
  }, [session]);

  async function open() {
    setError(false);
    setOpening(true);
    try {
      const result = await post<{ session_id: string }>("/sessions", { robot_id: robot, program_id: program, locale });
      sessionStorage.setItem("teachless-session", result.session_id);
      setSession(result.session_id);
    } catch {
      setError(true);
    } finally {
      setOpening(false);
    }
  }
  async function changeLocale(next: Locale) {
    setLocale(next);
    if (session) {
      try { await command(session, "locale", { locale: next }, null); }
      catch { setError(true); }
    }
  }

  const context = state.snapshot?.context;
  let revision = state.snapshot?.active_revision ?? null;
  for (const { event } of state.events.filter(({ seq }) => seq > (state.snapshot?.last_seq ?? 0))) {
    const accepted = custom(event, "review.decided");
    if (accepted?.decision === "accept") revision = accepted.revision_id;
  }
  const attachment = latestAttachment(state.events);

  return <>
    <header className="top">
      <h1>{copy.title}</h1>
      {context && <span className="selection">{context.robot_label} · {context.program_label}</span>}
      <select aria-label="Language" value={locale} onChange={(event) => void changeLocale(event.target.value as Locale)}>
        <option value="en">English</option><option value="de">Deutsch</option>
      </select>
    </header>
    {error && <p className="error" role="alert">{copy.actionError}</p>}
    {session && context ? <main className="workbench">
      <ChatPanel copy={copy} locale={locale} session={session} events={state.events} revision={revision} attachment={attachment} onSketchFocus={setSketchFocus} onEvidence={setEvidence}
        selected={dimension?.drawing.revision_id === revision ? dimension : null} />
      <Workspace copy={copy} session={session} attachment={attachment} events={state.events} sketchFocus={sketchFocus} revision={revision}
        evidence={evidence} closeEvidence={() => setEvidence(null)}
        onDimension={(drawing, dimension) => setDimension({ drawing, dimension })} />
    </main> : <main className="entry panel">
      <h2>{copy.intro}</h2>
      <p role="status">{robots.length ? copy.ready : copy.connect}</p>
      <label>{copy.arm}
        <select aria-label={copy.arm} value={robot} onChange={(event) => { setRobot(event.target.value); setProgram(""); }}>
          <option value="">{copy.select}</option>
          {robots.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
      </label>
      <label>{copy.program}
        <select aria-label={copy.program} value={program} disabled={!robot} onChange={(event) => setProgram(event.target.value)}>
          <option value="">{copy.select}</option>
          {robots.find((item) => item.id === robot)?.programs.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
      </label>
      <button className="primary" disabled={!program || opening || !!session} onClick={() => void open()}>{copy.open}</button>
    </main>}
  </>;
}
