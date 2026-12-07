import { useEffect, useRef, useState } from "react";
import {
  AmbientLight, BoxGeometry, BufferGeometry, Color, CylinderGeometry, DirectionalLight,
  Float32BufferAttribute, Mesh, MeshStandardMaterial, PerspectiveCamera, Scene, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { artifactUrl } from "../api/session";
import { brandColor } from "../brand/color";
import { movementLabel, simulationReason } from "../i18n/labels";
import type { Copy } from "../i18n/text";

type Geometry = {
  id?: number; body_id?: number;
  type: "mesh" | "box" | "cylinder"; size: [number, number, number];
  rgba: [number, number, number, number]; vertices?: number[]; indices?: number[];
};
type Frame = { t: number; step: string; positions: number[]; quaternions: number[] };
type Playback = { geometry: Geometry[]; frames: Frame[]; status: string; diagnostic?: {
  reason: string; geom_ids?: number[]; body_ids?: number[];
} };

function makeMesh(item: Geometry) {
  let geometry;
  if (item.type === "box") {
    geometry = new BoxGeometry(...item.size.map((value) => 2 * value));
  } else if (item.type === "cylinder") {
    geometry = new CylinderGeometry(item.size[0], item.size[0], 2 * item.size[1], 24);
    geometry.rotateX(Math.PI / 2);
  } else {
    geometry = new BufferGeometry();
    geometry.setAttribute("position", new Float32BufferAttribute(item.vertices ?? [], 3));
    geometry.setIndex(item.indices ?? []);
    geometry.computeVertexNormals();
  }
  return new Mesh(geometry, new MeshStandardMaterial({
    color: new Color(item.rgba[0], item.rgba[1], item.rgba[2]), roughness: .53,
  }));
}

export function RobotPlayback({ session, artifactId, copy, initialTime = 0, showDiagnostic = true }: {
  session: string; artifactId: string; copy: Copy; initialTime?: number; showDiagnostic?: boolean;
}) {
  const view = useRef<HTMLDivElement>(null);
  const drawAt = useRef<(seconds: number) => void>(() => {});
  const current = useRef(initialTime);
  const [time, setTime] = useState(initialTime);
  const [data, setData] = useState<Playback | null>(null);
  const [playing, setPlaying] = useState(false);
  const [step, setStep] = useState("");
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetch(artifactUrl(session, artifactId), { signal: controller.signal }).then((response) => {
      if (!response.ok) throw new Error("Trajectory not available");
      return response.json();
    }).then((trajectory: Playback) => { if (!controller.signal.aborted) setData(trajectory); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [session, artifactId]);

  useEffect(() => {
    if (!data || !view.current) return;
    const element = view.current;
    let renderer;
    try { renderer = new WebGLRenderer({ antialias: true }); }
    catch { setError(true); return; }
    element.appendChild(renderer.domElement);
    renderer.domElement.setAttribute("aria-label", copy.simulation);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    const scene = new Scene();
    scene.background = new Color(brandColor("--soft"));
    const camera = new PerspectiveCamera(38, 1, .01, 20);
    camera.up.set(0, 0, 1);
    camera.position.set(.66, -1.76, 1.42);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(.34, 0, .28);
    controls.update();
    const light = new DirectionalLight(brandColor("--bg"), 3);
    light.position.set(0, -2, 4);
    scene.add(light, new AmbientLight(brandColor("--bg"), 1.35));
    const meshes = data.geometry.map((item) => {
      const mesh = makeMesh(item);
      if ((item.id != null && data.diagnostic?.geom_ids?.includes(item.id))
        || (item.body_id && data.diagnostic?.body_ids?.includes(item.body_id))) {
        mesh.material.emissive.set(brandColor("--bad"));
        mesh.material.emissiveIntensity = .55;
      }
      return mesh;
    });
    scene.add(...meshes);
    const paint = () => renderer.render(scene, camera);
    controls.addEventListener("change", paint);
    const resize = new ResizeObserver(() => {
      const w = Math.max(1, element.clientWidth), h = Math.max(1, element.clientHeight);
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      paint();
    });
    resize.observe(element);
    drawAt.current = (seconds) => {
      let lo = 0, hi = data.frames.length - 1;
      while (lo < hi) {
        const mid = Math.floor((lo + hi + 1) / 2);
        if (data.frames[mid].t > seconds) hi = mid - 1;
        else lo = mid;
      }
      const frame = data.frames[lo];
      if (!frame) return;
      for (let i = 0; i < meshes.length; i++) {
        const j = i * 3, k = i * 4;
        meshes[i].position.fromArray(frame.positions, j);
        meshes[i].quaternion.fromArray(frame.quaternions, k);
      }
      setStep(frame.step);
      paint();
    };
    drawAt.current(current.current);
    return () => {
      resize.disconnect();
      controls.dispose();
      renderer.dispose();
      for (const mesh of meshes) { mesh.geometry.dispose(); mesh.material.dispose(); }
      renderer.domElement.remove();
      drawAt.current = () => {};
    };
  }, [data]);

  const duration = data?.frames.at(-1)?.t ?? 0;
  useEffect(() => {
    if (!playing) return;
    let requestId: number;
    let then = performance.now();
    function animate(now: number) {
      current.current = Math.min(duration, current.current + (now - then) / 1000);
      then = now;
      setTime(current.current);
      drawAt.current(current.current);
      if (current.current < duration) requestId = requestAnimationFrame(animate);
      else setPlaying(false);
    }
    requestId = requestAnimationFrame(animate);
    return () => cancelAnimationFrame(requestId);
  }, [playing, duration]);

  function seek(value: number) {
    current.current = value;
    setTime(value);
    drawAt.current(value);
  }

  const movement = movementLabel(step, copy);
  return <section className="playback" aria-label={copy.simulation}>
    <div className="viewer"><div className="viewport" ref={view} /></div>
    {error && <p role="alert">{copy.viewerError}</p>}
    {showDiagnostic && data?.diagnostic && <p role="alert">{simulationReason(data.diagnostic.reason, copy)}</p>}
    <div className="actions">
      <button className="btn" disabled={!duration} onClick={() => {
        if (current.current >= duration) seek(0);
        setPlaying(!playing);
      }}>{playing ? copy.pause : copy.play}</button>
      <input aria-label={copy.playbackTime} type="range" min={0} max={duration} step=".01"
        value={time} onChange={(event) => seek(Number(event.target.value))} />
      <output>{time.toFixed(2)} s{movement && ` · ${movement}`}</output>
    </div>
  </section>;
}
