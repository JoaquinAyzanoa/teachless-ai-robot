import type { Dimension } from "./DrawingView";

type Point = readonly [number, number];
export type SelectionSegment = readonly [Point, Point];
export const HIGHLIGHTER_WIDTH = 18;
type Stroke = ReadonlyArray<Pick<DOMPoint, "x" | "y">>;

const projectedAxes: Record<string, readonly string[]> = {
  top: ["length", "width"], front: ["length", "height"], right: ["width", "height"],
};

export function pointInView(group: SVGGraphicsElement, clientX: number, clientY: number) {
  const matrix = group.getScreenCTM();
  if (!matrix) return null;
  return new DOMPoint(clientX, clientY).matrixTransform(matrix.inverse());
}

function svgLine(element: Element): SelectionSegment | undefined {
  const attributes = ["x1", "y1", "x2", "y2"].map((name) => element.getAttribute(name));
  if (attributes.some((value) => value === null || !Number.isFinite(Number(value)))) return;
  const [x1, y1, x2, y2] = attributes.map(Number);
  return [[x1, y1], [x2, y2]];
}

export function dimensionSegments(svg: string, dimensions: Dimension[]) {
  // Read coordinates only. The SVG stays in the isolated image element.
  const sheet = new DOMParser().parseFromString(svg, "image/svg+xml");
  const outlines = Object.keys(projectedAxes).map((view) => {
    const children = [...(sheet.getElementById(`view-${view}`)?.children ?? [])];
    const paths = children.filter((element) => element.localName === "polyline" && !element.hasAttribute("stroke-dasharray"))
      .map((element) => {
        const values = (element.getAttribute("points") ?? "").trim().split(/[\s,]+/).map(Number);
        const result: Point[] = [];
        if (values.length < 4 || values.length % 2 !== 0 || !values.every(Number.isFinite)) return result;
        for (let i = 0; i < values.length; i += 2) result.push([values[i], values[i + 1]]);
        return result;
      });
    return { view, paths, vertices: paths.flat() };
  });
  return new Map(dimensions.map((dimension) => {
    const group = sheet.getElementById(dimension.dimension_id);
    const lines = [...(group?.querySelectorAll("line.dimension-line, line.extension-line") ?? [])];
    const segments = [...(dimension.selection_segments ?? []),
      ...lines.flatMap((line) => { const segment = svgLine(line); return segment ? [segment] : []; })];
    const anchors = lines.filter((line) => line.classList.contains("extension-line")).map(svgLine);
    const axis = projectedAxes[dimension.view_id]?.indexOf(dimension.parameter_id) ?? -1;
    if (dimension.feature_id === "body" && axis >= 0 && anchors.length === 2 && anchors[0] && anchors[1]) {
      const span = Math.abs(anchors[0][0][axis] - anchors[1][0][axis]);
      for (const { view, paths, vertices } of outlines) {
        const direction = projectedAxes[view].indexOf(dimension.parameter_id);
        if (direction < 0 || vertices.length === 0) continue;
        const [low, high] = vertices.reduce(([lower, upper], point) =>
          [Math.min(lower, point[direction]), Math.max(upper, point[direction])], [Infinity, -Infinity]);
        if (Math.abs(high - low - span) > .05) continue;
        for (const path of paths) {
          if (path.length !== 2) continue;
          const [a, b] = path;
          if (Math.abs(a[1 - direction] - b[1 - direction]) < .05 &&
              Math.abs(Math.abs(a[direction] - b[direction]) - span) < .05) segments.push([a, b]);
        }
      }
    }
    return [dimension.dimension_id, segments] as const;
  }));
}

function segmentDistance(x: number, y: number, [[ax, ay], [bx, by]]: SelectionSegment) {
  const dx = bx - ax, dy = by - ay;
  const lengthSquared = dx * dx + dy * dy;
  const t = lengthSquared ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / lengthSquared)) : 0;
  return Math.hypot(x - ax - t * dx, y - ay - t * dy);
}

export function markerHits(points: Stroke, dimensions: Dimension[], segments: ReadonlyMap<string, SelectionSegment[]>, radius: number) {
  const samples = points.flatMap(({ x, y }, i) => {
    if (i === 0) return [[x, y]];
    const previous = points[i - 1];
    const dx = x - previous.x, dy = y - previous.y;
    const count = Math.max(1, Math.ceil(Math.hypot(dx, dy) / (radius / 2)));
    return Array.from({ length: count }, (_, n) => [previous.x + dx * (n + 1) / count, previous.y + dy * (n + 1) / count]);
  });
  const scores = dimensions.map((dimension) => {
    const [x, y, w, h] = dimension.hit_box;
    const lines = segments.get(dimension.dimension_id) ?? [];
    const score = samples.reduce((sum, [px, py]) => sum + Number(
      Math.hypot(Math.max(x - px, 0, px - x - w), Math.max(y - py, 0, py - y - h)) <= radius ||
      lines.some((segment) => segmentDistance(px, py, segment) <= radius),
    ), 0);
    return { dimension, score };
  });
  const best = scores.reduce((highest, { score }) => Math.max(highest, score), 0);
  return scores.filter(({ score }) => score > 0 && score >= best * .5).map(({ dimension }) => dimension);
}
