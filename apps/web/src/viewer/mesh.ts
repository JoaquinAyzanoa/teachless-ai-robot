import { BufferGeometry, Float32BufferAttribute } from "three";

export type MeshData = {
  schema_version: "mesh.v1";
  revision_id: string;
  bounds_mm: [[number, number, number], [number, number, number]];
  vertices: number[];
  indices: number[];
  faces: { face_id: string; start: number; count: number }[];
};

export function geometryFor(data: MeshData) {
  const shape = new BufferGeometry();
  shape.setAttribute("position", new Float32BufferAttribute(data.vertices, 3));
  shape.setIndex(data.indices);
  shape.computeVertexNormals();
  shape.computeBoundingSphere();
  return shape;
}

export function triangleFace(data: MeshData, triangle: number): string | undefined {
  return data.faces.find(({ start, count }) => start <= triangle && triangle < start + count)?.face_id;
}
