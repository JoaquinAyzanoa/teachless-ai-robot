import type { Dimension } from "./DrawingView";

export function pointInView(group: SVGGraphicsElement, clientX: number, clientY: number) {
  const matrix = group.getScreenCTM();
  if (!matrix) return null;
  return new DOMPoint(clientX, clientY).matrixTransform(matrix.inverse());
}

export function markerHits(points: DOMPoint[], dimensions: Dimension[]) {
  return dimensions.filter(({ hit_box: [x, y, w, h] }) => points.some((point) =>
    point.x >= x && point.x <= x + w && point.y >= y && point.y <= y + h,
  ));
}
