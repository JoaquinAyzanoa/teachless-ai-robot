import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { CellScene, type Phase } from "./CellScene";
import type { Locale } from "../api/session";
import { homeText, type HomeCopy } from "./homeText";
import "./kit/diagram.css";
import "./kit/letters-assemble/moment.css";
import "./home.css";

const ICONS = "/home/icons/";
const LOCALE_KEY = "teachless-locale";

function storedLocale(): Locale {
  try { return localStorage.getItem(LOCALE_KEY) === "de" ? "de" : "en"; }
  catch { return "en"; }
}

function Icon({ name, size = 20 }: { name: string; size?: number }) {
  return <span className="h-glyph" aria-hidden="true"
    style={{ width: size, height: size, maskImage: `url(${ICONS}ui-${name}.svg)`, WebkitMaskImage: `url(${ICONS}ui-${name}.svg)` }} />;
}

function Diagram({ spec, label }: { spec: object; label: string }) {
  const host = useRef<HTMLDivElement>(null);
  const key = JSON.stringify(spec);
  useEffect(() => {
    let live = true;
    const el = host.current;
    let diagram: { destroy(): void } | undefined;
    void import("./kit/diagram.js").then(({ default: dg }) => {
      if (live && el) diagram = dg.mount(el, spec, { iconBase: ICONS });
    });
    return () => { live = false; diagram?.destroy(); el?.replaceChildren(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return <div className="dg" ref={host} role="img" aria-label={label} />;
}

function Statement({ copy }: { copy: HomeCopy["statement"] }) {
  const root = useRef<HTMLElement>(null);
  useEffect(() => {
    let live = true;
    const el = root.current;
    let instance: { destroy?(): void } | undefined;
    void Promise.all([import("./kit/lib.js"), import("./kit/letters-assemble/moment.js")]).then(([lib, moment]) => {
      if (live && el) instance = moment.default(el, { spread: 1 }, lib);
    });
    return () => { live = false; instance?.destroy?.(); };
  }, []);
  return <section className="h-band h-statement" ref={root} aria-labelledby="statement-title">
    <div className="wrap">
      <h2 id="statement-title" className="mo-la__type">{copy.title}</h2>
      <p className="mo-la__sub">{copy.sub}</p>
    </div>
  </section>;
}

function HeroWindow({ copy, locale }: { copy: HomeCopy["hero"]; locale: Locale }) {
  return <div className="h-window">
    <div className="h-window-bar">
      <span className="h-dots"><i /><i /><i /></span>
      <b>{copy.windowTitle}</b>
    </div>
    <div className="h-window-body">
      <aside className="h-points" aria-hidden="true">
        <span className="h-points-title">{copy.points}</span>
        {copy.pointRows.map(([name, value], index) => <div key={name} className="h-point" data-changed={index === 1 || undefined}>
          <span>{name}</span><small>{value}</small>
        </div>)}
      </aside>
      <div className="h-convo" aria-hidden="true">
        <div className="h-msg h-msg-me"><small>{copy.you}</small><p>{copy.ask}</p></div>
        <div className="h-tool"><Icon name="check" size={14} />{copy.tool}</div>
        <div className="h-msg h-msg-bot"><small>{copy.agent}</small><p>{copy.answer}</p></div>
        <div className="h-acts"><span>{copy.accept}</span><span>{copy.feedback}</span></div>
      </div>
      <div className="h-hero-cell">
        <CellScene compact locale={locale} label={copy.sim} playLabel={copy.play} pauseLabel={copy.pause} />
      </div>
    </div>
  </div>;
}

function VariantFigure({ copy }: { copy: HomeCopy["variants"] }) {
  return <svg className="h-variant" viewBox="0 0 560 360" role="img" aria-label={copy.figure}>
    <defs>
      <pattern id="h-grid" width="20" height="20" patternUnits="userSpaceOnUse">
        <path d="M20 0H0V20" fill="none" className="h-grid-line" />
      </pattern>
    </defs>
    <rect width="560" height="360" fill="url(#h-grid)" />
    <g className="h-fixture">
      <rect x="440" y="96" width="84" height="168" rx="10" />
      <text x="482" y="290" textAnchor="middle">{copy.fixture}</text>
      <circle cx="482" cy="180" r="9" />
    </g>
    <g className="h-part">
      <rect className="h-part-body" x="48" y="120" width="300" height="120" rx="10" />
    </g>
    <g className="h-grasp">
      <line x1="198" y1="96" x2="198" y2="264" />
      <circle cx="198" cy="180" r="11" />
      <text x="198" y="84" textAnchor="middle">{copy.grasp}</text>
    </g>
    <g className="h-dim">
      <line className="h-dim-line" x1="48" y1="304" x2="348" y2="304" />
      <text className="h-dim-a" x="198" y="332" textAnchor="middle">{copy.length} 100 mm</text>
      <text className="h-dim-b" x="228" y="332" textAnchor="middle">{copy.length} 120 mm</text>
    </g>
  </svg>;
}

function useInView<T extends Element>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new IntersectionObserver(([entry]) => {
      element.toggleAttribute("data-in", entry.isIntersecting);
    }, { threshold: .25 });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return ref;
}

const builder = `import cadquery as cq

def build(parameters):
    p = parameters
    L = p["overall_length"]
    W = p["overall_width"]
    T = p["overall_thickness"]
    pd = p["pocket_depth"]
    body = cq.Workplane("XY").box(L, W, T)
    pocket = (cq.Workplane("XY")
        .workplane(offset=T - pd)
        .rect(p["pocket_length"],
              p["pocket_width"])
        .extrude(pd + 1.0))
    return body.cut(pocket)`;

function CadFigure({ copy }: { copy: HomeCopy["cad"] }) {
  const ref = useInView<HTMLDivElement>();
  return <div className="platform h-cad" ref={ref} role="img" aria-label={copy.figure}>
    <figure className="h-cad-pane">
      <span className="h-cad-label">{copy.sketch}</span>
      <svg className="h-sketch" viewBox="0 0 320 240" aria-hidden="true">
        <rect className="h-sk-body" x="50" y="40" width="220" height="154" rx="3" />
        <rect className="h-sk-pocket" x="76" y="91" width="167" height="53" rx="2" />
        <circle className="h-sk-hole" cx="120" cy="117" r="9" />
        <circle className="h-sk-hole" cx="200" cy="117" r="9" />
        <path className="h-sk-dim" d="M50 24h220M50 18v12M270 18v12M34 40v154M28 40h12M28 194h12" />
        <text x="160" y="16" textAnchor="middle">100</text>
        <text x="20" y="121" textAnchor="middle" transform="rotate(-90 20 121)">70</text>
        <text x="160" y="164" textAnchor="middle">76 × 24</text>
        <text x="200" y="104" textAnchor="middle">Ø8</text>
        <ellipse className="h-sk-mark" cx="160" cy="117" rx="100" ry="40" pathLength="1" />
      </svg>
      <span className="h-cad-chip h-cad-ask">{copy.question}</span>
      <span className="h-cad-chip h-cad-answer">{copy.answer}</span>
    </figure>
    <figure className="h-cad-pane h-cad-code">
      <span className="h-cad-label">{copy.code}</span>
      <pre><code>{builder}</code></pre>
    </figure>
    <figure className="h-cad-pane">
      <span className="h-cad-label">{copy.measured}</span>
      <svg className="h-solid" viewBox="0 0 240 150" aria-hidden="true">
        <path className="h-so-top" d="M20 70 120 20 220 60 120 110Z" />
        <path className="h-so-left" d="M20 70 120 110v22L20 92Z" />
        <path className="h-so-right" d="M120 110 220 60v22l-100 50Z" />
        <path className="h-so-pocket" d="M62 66 118 38 176 61 120 89Z" />
        <ellipse className="h-so-hole" cx="100" cy="62" rx="7" ry="4" />
        <ellipse className="h-so-hole" cx="140" cy="68" rx="7" ry="4" />
      </svg>
      <ul className="h-cad-checks">
        {copy.checks.map(([name, value]) => <li key={name}><Icon name="check" size={14} /><span>{name}</span><b>{value}</b></li>)}
      </ul>
    </figure>
  </div>;
}

function LoopCard({ loop, delay }: { loop: HomeCopy["agents"]["loops"][number]; delay: number }) {
  const ref = useInView<HTMLElement>();
  return <article className="feat h-loop" ref={ref} style={{ "--loop-delay": `${delay}s` } as CSSProperties}>
    <strong>{loop.name}</strong>
    <div className="h-loop-body">
      <svg className="h-ring" viewBox="0 0 120 120" width="120" height="120" aria-hidden="true">
        <circle className="h-ring-track" cx="60" cy="60" r="44" />
        <g className="h-ring-pulse"><circle cx="60" cy="16" r="5" /></g>
        {[[60, 16], [104, 60], [60, 104], [16, 60]].map(([x, y], index) => <g key={index} className="h-ring-node" style={{ "--i": index } as CSSProperties}>
          <circle cx={x} cy={y} r="11" /><text x={x} y={y + 4} textAnchor="middle">{index + 1}</text>
        </g>)}
        <path className="h-ring-arrow" d="M56 60h8M61 56l4 4-4 4" />
      </svg>
      <ol>{loop.nodes.map((node, index) => <li key={node} style={{ "--i": index } as CSSProperties}>{node}</li>)}</ol>
    </div>
    <p>{loop.text}</p>
  </article>;
}

function SimStory({ copy, locale }: { copy: HomeCopy["simulation"]; locale: Locale }) {
  const [phase, setPhase] = useState<Phase | null>(null);
  const order: Phase[] = ["failed", "rule", "passed"];
  return <div className="platform h-sim" data-phase={phase ?? undefined}>
    <CellScene story locale={locale} label={copy.label} playLabel={copy.play} pauseLabel={copy.pause} onPhase={setPhase} />
    <span className="h-sim-scenario pill">{copy.scenario}</span>
    {order.map((name) => <div key={name} className="h-sim-card" data-kind={name} data-on={phase === name || undefined}>
      <Icon name={name === "failed" ? "x" : name === "rule" ? "book-check" : "check"} size={18} />
      <div><strong>{copy.phases[name][0]}</strong><p>{copy.phases[name][1]}</p></div>
    </div>)}
    <ol className="h-sim-steps" aria-hidden="true">
      {order.map((name) => <li key={name} data-kind={name} data-on={phase === name || undefined}>{copy.steps[name]}</li>)}
    </ol>
  </div>;
}

const angles = ["−8°", "−4°", "+4°", "+8°"];
const tilt = [-8, -4, 4, 8];

export function Home() {
  const [locale, setLocale] = useState<Locale>(storedLocale);
  const copy = homeText[locale];

  useEffect(() => {
    document.documentElement.lang = locale;
    document.title = copy.pageTitle;
    try { localStorage.setItem(LOCALE_KEY, locale); } catch { /* storage unavailable */ }
  }, [locale, copy.pageTitle]);

  useEffect(() => {
    if (!("IntersectionObserver" in window)) return;
    const sections = [...document.querySelectorAll<HTMLElement>(".home main > section:not(.h-hero):not(.h-statement)")];
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.setAttribute("data-rv", "in");
        observer.unobserve(entry.target);
      }
    }, { rootMargin: "0px 0px -12% 0px", threshold: .12 });
    for (const section of sections) {
      if (section.getAttribute("data-rv") === "in") continue;
      section.setAttribute("data-rv", "wait");
      observer.observe(section);
    }
    return () => observer.disconnect();
  }, []);

  const lanes = useMemo(() => ({
    layout: "lanes", size: [1200, 400], curve: "curve", alt: copy.semantic.diagram.alt,
    input: { label: copy.semantic.diagram.input, icon: "ui:ruler", sub: copy.semantic.diagram.inputSub },
    core: { label: copy.semantic.diagram.core, icon: "ui:network" },
    lanes: copy.semantic.diagram.lanes.map(([label, sub], index) => ({
      label, sub, done: true, icon: ["ui:hand-grab", "ui:shield-check", "ui:map-pin"][index],
    })),
  }), [copy]);

  const tree = useMemo(() => {
    const d = copy.evidence.diagram;
    return {
      layout: "tree", alt: d.alt,
      root: {
        label: d.root, icon: "ui:hand-grab", children: [
          { label: d.calc, icon: "ui:calculator", children: [{ label: d.calcValue, done: true }] },
          { label: d.rule, icon: "ui:book-check", children: [{ label: d.ruleName, done: true }] },
          { label: d.support, icon: "ui:history", children: [
            { label: d.supportHistory, done: true }, { label: d.supportHoldout, done: true }, { label: d.supportDecision, done: true },
          ] },
          { label: d.measure, icon: "ui:ruler", children: [{ label: d.measureValue, done: true }] },
          { label: d.frame, icon: "ui:map-pin", children: [{ label: d.frameValue, done: true }] },
        ],
      },
    };
  }, [copy]);

  const tiles = useInView<HTMLUListElement>();
  const tools = [
    ["claude", "Claude", 40, 40], ["python", "Python", 40, 40], ["fastapi", "FastAPI", 40, 40],
    ["react", "React", 40, 36], ["typescript", "TypeScript", 40, 40], ["vitejs", "Vite", 40, 40],
    ["threejs", "Three.js", 40, 40], ["sqlite", "SQLite", 40, 40], ["neo4j", "Neo4j", 40, 40],
    ["playwright", "Playwright", 40, 30], ["pytest", "pytest", 40, 40],
  ] as const;
  const textTools = ["CadQuery", "OpenCascade", "Podman", "MuJoCo", "mink", "Cytoscape.js", "AG-UI"];

  return <div className="home">
    <a className="h-skip" href="#main">{copy.skip}</a>
    <header className="top h-top">
      <div className="wrap hdr">
        <a className="h-brand" href="/">
          <span className="logo"><img src="/brand/logo-hell.png" width="1000" height="234" alt="AI Impact Network" /></span>
          <span className="h-product">{copy.product}</span>
        </a>
        <nav className="h-nav" aria-label={copy.nav}>
          <a href="#rules">{copy.links.rules}</a>
          <a href="#semantic">{copy.links.semantic}</a>
          <a href="#evidence">{copy.links.evidence}</a>
          <a href="#agents">{copy.links.agents}</a>
          <a href="#simulation">{copy.links.simulation}</a>
          <a href="#roadmap">{copy.links.roadmap}</a>
        </nav>
        <div className="lang" role="group" aria-label={copy.language}>
          <button type="button" lang="en" aria-label="English" aria-pressed={locale === "en"} onClick={() => setLocale("en")}>EN</button>
          <button type="button" lang="de" aria-label="Deutsch" aria-pressed={locale === "de"} onClick={() => setLocale("de")}>DE</button>
        </div>
        <a className="btn sm pri" href="/demo">{copy.demo}</a>
      </div>
    </header>

    <main id="main">
      <section className="h-hero" aria-labelledby="hero-title">
        <div className="wrap h-hero-text" data-enter>
          <h1 id="hero-title">{copy.hero.title}<span className="grad">{copy.hero.titleGrad}</span></h1>
          <p className="h-lead">{copy.hero.lead}</p>
          <div className="h-cta">
            <a className="btn pri lg" href="/demo">{copy.openDemo}<Arrow /></a>
          </div>
        </div>
        <div className="wrap h-hero-frame" data-enter>
          <HeroWindow copy={copy.hero} locale={locale} />
        </div>
      </section>

      <section className="h-band h-soft" id="variants" aria-labelledby="variants-title">
        <div className="wrap h-split">
          <div>
            <span className="eyebrow">{copy.variants.eyebrow}</span>
            <h2 id="variants-title">{copy.variants.title}</h2>
            <p className="h-lead">{copy.variants.lead}</p>
            <dl className="h-rows">
              {copy.variants.rows.map(([term, text], index) => <div key={term}>
                <dt><Icon name={["ruler", "arrow-up-from-line", "map-pin"][index]} />{term}</dt>
                <dd>{text}</dd>
              </div>)}
            </dl>
          </div>
          <div className="platform h-figure"><VariantFigure copy={copy.variants} /></div>
        </div>
      </section>

      <Statement key={locale} copy={copy.statement} />

      <section className="h-band h-soft" id="rules" aria-labelledby="rules-title">
        <div className="wrap h-split">
          <div>
            <span className="eyebrow">{copy.rules.eyebrow}</span>
            <h2 id="rules-title">{copy.rules.title}</h2>
            <p className="h-lead">{copy.rules.lead}</p>
            <ol className="h-steps">
              {copy.rules.steps.map(([title, text]) => <li key={title}><strong>{title}</strong><span>{text}</span></li>)}
            </ol>
          </div>
          <div className="h-rule-stack">
            <article className="platform h-rule">
              <header>
                <span className="h-tile"><Icon name="book-check" size={22} /></span>
                <div><small>{copy.rules.card}</small><strong>{copy.rules.cardName}</strong></div>
                <span className="pill p-ok">{copy.rules.approved}</span>
              </header>
              <code className="h-formula">{copy.rules.formula}</code>
              <dl>
                <div><dt>{copy.rules.frame}</dt><dd>{copy.rules.frameValue}</dd></div>
                <div><dt>{copy.rules.scope}</dt><dd>{copy.rules.scopeValue}</dd></div>
                <div><dt>{copy.rules.source}</dt><dd>{copy.rules.sourceValue}</dd></div>
                <div><dt>{copy.rules.check}</dt><dd><Icon name="check" size={16} />{copy.rules.checkValue}</dd></div>
              </dl>
              <div className="h-exception">
                <strong><Icon name="triangle-alert" size={16} />{copy.rules.exception}</strong>
                <p>{copy.rules.exceptionText}</p>
              </div>
            </article>
            <article className="panel h-order">
              <strong>{copy.rules.order}</strong>
              <ol>
                {copy.rules.orderRows.map((row, index) => <li key={row} data-first={index === 0 || undefined}>
                  <b>{index + 1}</b><span>{row}<small>{copy.rules.orderNotes[index]}</small></span>
                </li>)}
              </ol>
            </article>
          </div>
        </div>
      </section>

      <section className="h-band" id="semantic" aria-labelledby="semantic-title">
        <div className="wrap h-stacked">
          <div className="h-head">
            <span className="eyebrow">{copy.semantic.eyebrow}</span>
            <h2 id="semantic-title">{copy.semantic.title}</h2>
            <p className="h-lead">{copy.semantic.lead}</p>
            <ul className="h-chips">{copy.semantic.chips.map((chip) => <li key={chip} className="pill">{chip}</li>)}</ul>
          </div>
          <div className="platform h-diagram"><Diagram spec={lanes} label={copy.semantic.diagram.alt} /></div>
          <p className="h-note"><Icon name="scan-line" size={18} />{copy.semantic.pending}</p>
        </div>
      </section>

      <section className="h-band h-soft" id="evidence" aria-labelledby="evidence-title">
        <div className="wrap h-stacked">
          <div className="h-head">
            <span className="eyebrow">{copy.evidence.eyebrow}</span>
            <h2 id="evidence-title">{copy.evidence.title}</h2>
          </div>
          <div className="h-trace">
            <div className="platform h-diagram"><Diagram spec={tree} label={copy.evidence.diagram.alt} /></div>
            <div className="h-trace-side">
              <ul className="h-sources">
                {copy.evidence.sources.map(([term, text], index) => <li key={term}>
                  <span className="h-tile"><Icon name={["history", "flask-conical", "user-check", "ruler", "brain"][index]} size={18} /></span>
                  <div><strong>{term}</strong><p>{text}</p></div>
                </li>)}
              </ul>
            </div>
          </div>
        </div>
      </section>

      <section className="h-band" id="cad" aria-labelledby="cad-title">
        <div className="wrap h-stacked">
          <div className="h-head">
            <span className="eyebrow">{copy.cad.eyebrow}</span>
            <h2 id="cad-title">{copy.cad.title}</h2>
            <p className="h-lead">{copy.cad.lead}</p>
          </div>
          <CadFigure copy={copy.cad} />
          <ol className="h-flow">
            {copy.cad.steps.map(([title, text]) => <li key={title}><strong>{title}</strong><span>{text}</span></li>)}
          </ol>
        </div>
      </section>

      <section className="h-band h-soft" id="agents" aria-labelledby="agents-title">
        <div className="wrap h-stacked">
          <div className="h-head">
            <span className="eyebrow">{copy.agents.eyebrow}</span>
            <h2 id="agents-title">{copy.agents.title}</h2>
            <p className="h-lead">{copy.agents.lead}</p>
          </div>
          <div className="h-loops">
            {copy.agents.loops.map((loop, index) => <LoopCard key={loop.name} loop={loop} delay={index * 0.6} />)}
          </div>
          <div className="h-harness">
            <div className="h-harness-head">
              <strong>{copy.agents.harnessTitle}</strong>
              <p>{copy.agents.harnessLead}</p>
            </div>
            <dl>
              {copy.agents.harness.map(([term, text]) => <div key={term}><dt>{term}</dt><dd>{text}</dd></div>)}
            </dl>
          </div>
          <div className="h-tools" aria-label={copy.agents.tools}>
            {tools.map(([file, name, w, h]) => <span key={file} className="h-tool-mark" title={name}>
              <img src={`${ICONS}${file}.svg`} width={w} height={h} alt={name} />
            </span>)}
            {textTools.map((name) => <span key={name} className="pill">{name}</span>)}
          </div>
        </div>
      </section>

      <section className="h-band" id="simulation" aria-labelledby="simulation-title">
        <div className="wrap h-split h-split-wide">
          <div>
            <span className="eyebrow">{copy.simulation.eyebrow}</span>
            <h2 id="simulation-title">{copy.simulation.title}</h2>
            <p className="h-lead">{copy.simulation.lead}</p>
            <dl className="h-facts">
              {copy.simulation.facts.map(([term, text]) => <div key={term}>
                <dt><Icon name="check" size={16} />{term}</dt><dd>{text}</dd>
              </div>)}
            </dl>
          </div>
          <SimStory copy={copy.simulation} locale={locale} />
        </div>
      </section>

      <section className="h-band h-soft" id="validation" aria-labelledby="validation-title">
        <div className="wrap h-split">
          <div>
            <span className="eyebrow">{copy.validation.eyebrow}</span>
            <h2 id="validation-title">{copy.validation.title}</h2>
            <ol className="h-timeline">
              {copy.validation.steps.map(([title, text]) => <li key={title}><strong>{title}</strong><span>{text}</span></li>)}
            </ol>
          </div>
          <div className="h-scenarios">
            <div className="h-kpi"><b className="grad">{copy.validation.kpiValue}</b><span>{copy.validation.kpi}</span></div>
            <ul className="h-grid8" ref={tiles}>
              {[1, 2].flatMap((pickup) => angles.map((angle, index) => <li key={`${pickup}${angle}`}>
                <svg viewBox="0 0 80 52" width="80" height="52" aria-hidden="true">
                  <rect className="h-tray" x="6" y="6" width="68" height="40" rx="6" />
                  <g transform={`translate(${pickup === 1 ? -6 : 6} 0)`}>
                    <rect className="h-mini" x="22" y="17" width="36" height="18" rx="3"
                      style={{ "--yaw": `${tilt[index]}deg`, animationDelay: `${((pickup - 1) * 4 + index) * 70}ms` } as CSSProperties} />
                  </g>
                  <rect className="h-jaw h-jaw-top" x="32" y="2" width="16" height="7" rx="2" style={{ animationDelay: `${((pickup - 1) * 4 + index) * 70}ms` }} />
                  <rect className="h-jaw h-jaw-bottom" x="32" y="43" width="16" height="7" rx="2" style={{ animationDelay: `${((pickup - 1) * 4 + index) * 70}ms` }} />
                </svg>
                <span>{copy.validation.scenarioLabel} {(pickup - 1) * 4 + index + 1}</span>
                <small>{copy.validation.pickup} {pickup} · {angle}</small>
                <em className="pill p-ok">{copy.validation.passed}</em>
              </li>))}
            </ul>
            <p className="h-checks">{copy.validation.checks}</p>
          </div>
        </div>
      </section>


      <section className="h-band" id="impact" aria-labelledby="impact-title">
        <div className="wrap h-stacked">
          <div className="h-head">
            <span className="eyebrow">{copy.impact.eyebrow}</span>
            <h2 id="impact-title">{copy.impact.title}</h2>
          </div>
          <div className="h-impact" role="table" aria-labelledby="impact-title">
            <div className="h-impact-row h-impact-head" role="row">
              <span role="columnheader">{copy.impact.today}</span>
              <span role="columnheader">{copy.impact.with}</span>
            </div>
            {copy.impact.rows.map(([today, next]) => <div key={today} className="h-impact-row" role="row">
              <span role="cell">{today}</span>
              <span role="cell"><Icon name="check" size={16} />{next}</span>
            </div>)}
          </div>
        </div>
      </section>

      <section className="h-band h-soft" id="market" aria-labelledby="market-title">
        <div className="wrap h-stacked">
          <div className="h-head">
            <span className="eyebrow">{copy.market.eyebrow}</span>
            <h2 id="market-title">{copy.market.title}</h2>
          </div>
          <div className="h-audience">
            {copy.market.audiences.map(([name, text], index) => <article key={name} className="feat">
              <span className="h-tile"><Icon name={["boxes", "network", "users"][index]} size={20} /></span>
              <strong>{name}</strong><p>{text}</p>
            </article>)}
          </div>
          <div className="platform h-compare">
            <table>
              <caption>{copy.market.compareTitle}</caption>
              <thead><tr><td />{copy.market.columns.map((column, index) => <th key={column} scope="col" data-us={index === 2 || undefined}>{column}</th>)}</tr></thead>
              <tbody>
                {copy.market.compare.map(([row, values]) => <tr key={row}>
                  <th scope="row">{row}</th>
                  {values.map((value, index) => <td key={index} data-us={index === 2 || undefined} data-label={copy.market.columns[index]}>
                    <span className="h-mark" data-yes={value || undefined}>{value ? copy.market.yes : copy.market.no}</span>
                  </td>)}
                </tr>)}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="h-band" id="roadmap" aria-labelledby="roadmap-title">
        <div className="wrap h-stacked">
          <div className="h-head">
            <span className="eyebrow">{copy.roadmap.eyebrow}</span>
            <h2 id="roadmap-title">{copy.roadmap.title}</h2>
          </div>
          <ol className="h-roadmap">
            {copy.roadmap.steps.map(([when, title, text], index) => <li key={title} data-now={index === 0 || undefined}>
              <small>{when}</small><strong>{title}</strong><p>{text}</p>
            </li>)}
          </ol>
        </div>
      </section>

      <section className="h-close" aria-labelledby="close-title">
        <div className="wrap">
          <h2 id="close-title" className="h-close-word">{copy.close.word}</h2>
          <p className="h-lead">{copy.close.lead}</p>
          <a className="btn pri lg" href="/demo">{copy.openDemo}<Arrow /></a>
        </div>
      </section>
    </main>

    <footer className="h-footer">
      <div className="wrap">
        <span className="logo"><img src="/brand/logo.png" width="1000" height="238" alt="AI Impact Network" /></span>
        <p><strong>{copy.product}</strong> · {copy.footer.line}</p>
        <p>{copy.footer.scope}</p>
      </div>
    </footer>
  </div>;
}

function Arrow() {
  return <svg className="h-arrow" viewBox="0 0 12 12" width="14" height="14" aria-hidden="true">
    <path d="M1 6h8" /><path d="M4.5 2.5 8 6l-3.5 3.5" />
  </svg>;
}
