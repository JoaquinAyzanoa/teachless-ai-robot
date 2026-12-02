import { useEffect, useRef, useState } from "react";
import {
  AmbientLight, Color, DirectionalLight, Mesh, MeshStandardMaterial, PerspectiveCamera, Raycaster,
  Scene, Vector2, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { geometryFor, triangleFace, type MeshData } from "./mesh";

export function PartViewer({ data, copy, onFace, overlay, focus }: {
  data: MeshData;
  copy: { resetView: string; viewerError: string; modelView: string };
  onFace?: (face: string | null) => void;
  overlay?: MeshData;
  focus?: [number, number, number] | null;
}) {
  const mount = useRef<HTMLDivElement>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const handler = useRef(onFace);
  const [unavailable, setUnavailable] = useState(false);
  handler.current = onFace;

  useEffect(() => {
    const element = mount.current;
    if (!element) return;
    let renderer;
    try {
      renderer = new WebGLRenderer({ antialias: true });
    } catch {
      setUnavailable(true);
      return;
    }
    setUnavailable(false);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.domElement.setAttribute("aria-label", copy.modelView);
    element.appendChild(renderer.domElement);
    const scene = new Scene();
    scene.background = new Color("#f3f7fc");
    const geometry = geometryFor(data);
    const material = new MeshStandardMaterial({ color: "#5186bb", roughness: .48, metalness: .12 });
    const object = new Mesh(geometry, material);
    scene.add(object, new AmbientLight(0xffffff, 1.45));
    const overlayGeometry = overlay ? geometryFor(overlay) : null;
    const overlayMaterial = overlayGeometry ? new MeshStandardMaterial({
      color: "#e25358", transparent: true, opacity: .43, depthWrite: false,
      polygonOffset: true, polygonOffsetFactor: -1,
    }) : null;
    if (overlayGeometry && overlayMaterial) {
      scene.add(new Mesh(overlayGeometry, overlayMaterial));
    }
    const key = new DirectionalLight(0xffffff, 2.4);
    key.position.set(1, -3, 5);
    scene.add(key);
    const sphere = geometry.boundingSphere;
    const center = focus ? new Vector3(...focus) : sphere?.center ?? new Vector3();
    const radius = Math.max(sphere?.radius ?? 1, 1);
    const camera = new PerspectiveCamera(38, 1, radius * .002, radius * 100);
    camera.up.set(0, 0, 1);
    camera.position.copy(center).add(new Vector3(1.7, -2.35, 1.65).multiplyScalar(radius));
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(center);
    controls.update();
    controls.saveState();
    controlsRef.current = controls;
    const paint = () => renderer.render(scene, camera);
    controls.addEventListener("change", paint);
    const observer = new ResizeObserver(() => {
      const width = Math.max(1, element.clientWidth), height = Math.max(1, element.clientHeight);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      paint();
    });
    observer.observe(element);
    const mouse = new Vector2();
    const raycaster = new Raycaster();
    let pointer: [number, number] | null = null;
    const down = (event: PointerEvent) => { pointer = [event.clientX, event.clientY]; };
    const up = (event: PointerEvent) => {
      if (!pointer || Math.hypot(event.clientX - pointer[0], event.clientY - pointer[1]) > 5) return;
      const bounds = renderer.domElement.getBoundingClientRect();
      mouse.set((event.clientX - bounds.left) / bounds.width * 2 - 1,
        -((event.clientY - bounds.top) / bounds.height) * 2 + 1);
      raycaster.setFromCamera(mouse, camera);
      const hit = raycaster.intersectObject(object)[0];
      handler.current?.(hit?.faceIndex != null ? triangleFace(data, hit.faceIndex) ?? null : null);
    };
    renderer.domElement.addEventListener("pointerdown", down);
    renderer.domElement.addEventListener("pointerup", up);
    return () => {
      controlsRef.current = null;
      observer.disconnect();
      controls.dispose();
      geometry.dispose();
      material.dispose();
      overlayGeometry?.dispose();
      overlayMaterial?.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  // Keep the viewport, camera and orbit controller attached to the same mesh.
  }, [data, overlay, focus]);

  return <div className="viewer">
    <div className="viewport" ref={mount} />
    {unavailable && <p role="alert">{copy.viewerError}</p>}
    <button type="button" className="viewer-reset" disabled={unavailable}
      onClick={() => controlsRef.current?.reset()}>{copy.resetView}</button>
  </div>;
}
