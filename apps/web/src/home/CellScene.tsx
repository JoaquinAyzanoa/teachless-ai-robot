import { useEffect, useRef, useState } from "react";
import {
  BoxGeometry, BufferAttribute, BufferGeometry, Color, CylinderGeometry, DirectionalLight, HemisphereLight,
  Mesh, MeshStandardMaterial, PerspectiveCamera, Quaternion, Scene, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import type { Locale } from "../api/session";
import { brandColor } from "../brand/color";
import { movementLabel } from "../i18n/labels";
import { text } from "../i18n/text";

type Geometry = {
  type: "mesh" | "box" | "cylinder"; size: [number, number, number]; rgba: number[]; body: number;
  positions?: [number, number]; indices?: [number, number, number]; pose: number[];
};
type Run = {
  status: string; diagnostic?: { reason: string; step: string; time: number } | null;
  tracks: { offset: number; count: number; ids: number[] }; frames: { t: number; step: string }[];
};
type Loaded = Run & { poses: Float32Array };
export type Phase = "failed" | "rule" | "passed";

const BASE = "/home/cell/";
const PART_BODY = 22;
const STILL_STEP = "transfer";
const HOLD = { failed: 2.6, rule: 3.4, passed: 2.2 };
const PASS_SPEED: Record<string, number> = { close: 3.5 };

function warp(frames: Run["frames"], speed: Record<string, number>) {
  let shown = 0;
  return frames.map((frame, index) => {
    if (index) shown += (frame.t - frames[index - 1].t) / (speed[frame.step] ?? 1);
    return { ...frame, t: shown };
  });
}

async function load(name: string) {
  const [run, bin] = await Promise.all([
    fetch(`${BASE}${name}.json`).then((r) => { if (!r.ok) throw new Error(name); return r.json(); }),
    fetch(`${BASE}${name}.bin`).then((r) => { if (!r.ok) throw new Error(name); return r.arrayBuffer(); }),
  ]);
  return { run, bin } as { run: Run & { geometry?: Geometry[] }; bin: ArrayBuffer };
}

function shape(item: Geometry, bin: ArrayBuffer) {
  if (item.type === "box") return new BoxGeometry(...item.size.map((value) => 2 * value));
  if (item.type === "cylinder") {
    const geometry = new CylinderGeometry(item.size[0], item.size[0], 2 * item.size[1], 24);
    geometry.rotateX(Math.PI / 2);
    return geometry;
  }
  const geometry = new BufferGeometry();
  const [offset, count] = item.positions!;
  geometry.setAttribute("position", new BufferAttribute(new Float32Array(bin, offset, count), 3));
  const [at, length, bytes] = item.indices!;
  geometry.setIndex(new BufferAttribute(bytes === 4 ? new Uint32Array(bin, at, length) : new Uint16Array(bin, at, length), 1));
  geometry.computeVertexNormals();
  return geometry;
}

function colour(item: Geometry) {
  if (item.body === PART_BODY) return new Color(brandColor("--blue"));
  if (item.body === 0) return new Color(item.rgba[0], item.rgba[1], item.rgba[2]);
  return new Color(item.body <= 6 ? brandColor("--line2") : brandColor("--fg2"));
}

export function CellScene({ locale, label, pauseLabel, playLabel, story, compact, onPhase }: {
  locale: Locale; label: string; pauseLabel: string; playLabel: string;
  story?: boolean; compact?: boolean; onPhase?: (phase: Phase | null) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const bar = useRef<HTMLSpanElement>(null);
  const control = useRef<{ setPlaying(value: boolean): void } | null>(null);
  const phaseCallback = useRef(onPhase);
  phaseCallback.current = onPhase;
  const [step, setStep] = useState("");
  const [playing, setPlaying] = useState(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const element = host.current;
    if (!element) return;
    let disposed = false;
    let cleanup = () => {};
    const near = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      near.disconnect();
      void Promise.all([load("scene"), story ? load("fail") : Promise.resolve(null)])
        .then(([scene, fail]) => { if (!disposed) cleanup = start(element, scene, fail); })
        .catch(() => { if (!disposed) setFailed(true); });
    }, { rootMargin: "600px 0px" });
    near.observe(element);
    return () => { disposed = true; near.disconnect(); cleanup(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function start(element: HTMLDivElement, scene: Awaited<ReturnType<typeof load>>, fail: Awaited<ReturnType<typeof load>> | null) {
    let renderer: WebGLRenderer;
    try { renderer = new WebGLRenderer({ antialias: true }); }
    catch { setFailed(true); return () => {}; }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.domElement.setAttribute("role", "img");
    renderer.domElement.setAttribute("aria-label", label);
    element.appendChild(renderer.domElement);

    const world = new Scene();
    world.background = new Color(brandColor("--soft"));
    const camera = new PerspectiveCamera(compact ? 30 : 34, 1, .01, 20);
    camera.up.set(0, 0, 1);
    camera.position.set(1.15, -1.75, 1.2);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(.26, .02, .3);
    controls.enableZoom = false;
    controls.enablePan = false;
    controls.enabled = !compact;
    controls.update();
    const sun = new DirectionalLight(brandColor("--bg"), 2.6);
    sun.position.set(.6, -1.5, 3);
    world.add(sun, new HemisphereLight(brandColor("--bg"), brandColor("--line2"), 1.6));

    const geometry = scene.run.geometry!;
    const meshes = geometry.map((item) => {
      const arm = item.body > 0 && item.body <= 6;
      const mesh = new Mesh(shape(item, scene.bin), new MeshStandardMaterial({
        color: colour(item), roughness: arm ? .38 : .55, metalness: arm ? .25 : 0,
      }));
      mesh.position.fromArray(item.pose, 0);
      mesh.quaternion.fromArray(item.pose, 3);
      return mesh;
    });
    world.add(...meshes);
    const part = meshes.filter((_, index) => geometry[index].body === PART_BODY);
    const alarm = new Color(brandColor("--bad")), normal = new Color(brandColor("--blue"));
    const highlight = (on: boolean) => part.forEach((mesh) => {
      (mesh.material as MeshStandardMaterial).color.copy(on ? alarm : normal);
    });

    const asRun = (source: Awaited<ReturnType<typeof load>>): Loaded => ({
      ...source.run, poses: new Float32Array(source.bin, source.run.tracks.offset, source.run.frames.length * source.run.tracks.count * 7),
    });
    const pass = asRun(scene);
    pass.frames = warp(pass.frames, PASS_SPEED);
    const failRun = fail ? asRun(fail) : null;
    const a = new Vector3(), b = new Vector3(), qa = new Quaternion(), qb = new Quaternion();

    function pose(run: Loaded, seconds: number) {
      let i = 0;
      while (i < run.frames.length - 2 && run.frames[i + 1].t <= seconds) i++;
      const j = Math.min(i + 1, run.frames.length - 1);
      const span = run.frames[j].t - run.frames[i].t;
      const k = span > 0 ? Math.min(1, Math.max(0, (seconds - run.frames[i].t) / span)) : 0;
      run.tracks.ids.forEach((index, track) => {
        const p = (i * run.tracks.count + track) * 7, q = (j * run.tracks.count + track) * 7;
        a.fromArray(run.poses, p); b.fromArray(run.poses, q);
        qa.fromArray(run.poses, p + 3); qb.fromArray(run.poses, q + 3);
        meshes[index].position.lerpVectors(a, b, k);
        meshes[index].quaternion.slerpQuaternions(qa, qb, k);
      });
      return run.frames[i].step;
    }

    type Segment = { run: Loaded; length: number; play: boolean; phase: Phase | null; red: boolean };
    const passLength = pass.frames.at(-1)!.t;
    const segments: Segment[] = failRun ? [
      { run: failRun, length: failRun.frames.at(-1)!.t, play: true, phase: null, red: false },
      { run: failRun, length: HOLD.failed, play: false, phase: "failed", red: true },
      { run: failRun, length: HOLD.rule, play: false, phase: "rule", red: false },
      { run: pass, length: passLength, play: true, phase: null, red: false },
      { run: pass, length: HOLD.passed, play: false, phase: "passed", red: false },
    ] : [{ run: pass, length: passLength, play: true, phase: null, red: false }];
    const total = segments.reduce((sum, s) => sum + s.length, 0);
    let lastPhase: Phase | null | undefined;

    function draw(seconds: number) {
      let at = seconds, segment = segments[0];
      for (const s of segments) { segment = s; if (at < s.length) break; at -= s.length; }
      const name = pose(segment.run, segment.play ? at : segment.run.frames.at(-1)!.t);
      highlight(segment.red);
      if (segment.phase !== lastPhase) { lastPhase = segment.phase; phaseCallback.current?.(segment.phase); }
      setStep(name);
      if (bar.current) bar.current.style.transform = `scaleX(${seconds / total})`;
      renderer.render(world, camera);
    }

    const still = pass.frames.find((frame) => frame.step === STILL_STEP)?.t ?? 0;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let time = reduce ? total - HOLD.passed - passLength + still : 0;
    let running = !reduce, visible = false, raf = 0, then = 0;
    const resize = new ResizeObserver(() => {
      const w = Math.max(1, element.clientWidth), h = Math.max(1, element.clientHeight);
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      draw(time);
    });
    function tick(now: number) {
      raf = 0;
      if (!running || !visible) return;
      time = (time + Math.min(.05, (now - then) / 1000)) % total;
      then = now;
      draw(time);
      raf = requestAnimationFrame(tick);
    }
    function wake() {
      if (running && visible && !raf) { then = performance.now(); raf = requestAnimationFrame(tick); }
    }
    const view = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; wake(); });
    view.observe(element);
    resize.observe(element);
    controls.addEventListener("change", () => draw(time));
    control.current = { setPlaying(value) { running = value; setPlaying(value); wake(); } };
    setPlaying(running);
    setReady(true);
    draw(time);

    return () => {
      cancelAnimationFrame(raf);
      view.disconnect();
      resize.disconnect();
      controls.dispose();
      for (const mesh of meshes) { mesh.geometry.dispose(); (mesh.material as MeshStandardMaterial).dispose(); }
      renderer.dispose();
      renderer.domElement.remove();
      control.current = null;
    };
  }

  const movement = step ? movementLabel(step, text[locale]) : undefined;
  const toggle = <button type="button" className="btn sm" disabled={!ready}
    onClick={() => control.current?.setPlaying(!playing)}>{playing ? pauseLabel : playLabel}</button>;
  return <div className="h-cell" data-compact={compact || undefined}>
    <div className="h-cell-view" ref={host} />
    {failed && <p className="h-cell-fallback">{label}</p>}
    {compact ? <div className="h-cell-corner">{toggle}</div> : <div className="h-cell-bar">
      {toggle}
      <span className="h-cell-track"><span ref={bar} /></span>
      <output>{movement ?? ""}</output>
    </div>}
  </div>;
}
