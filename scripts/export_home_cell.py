"""Pack a recorded MuJoCo trajectory into the compact scene the Home page plays.

    .venv/bin/python scripts/export_home_cell.py data/artifacts/<id>/B-base-p4.json scene
    .venv/bin/python scripts/export_home_cell.py data/artifacts/<id>/B-base-p4.json fail --poses-only

Writes apps/web/public/home/cell/<name>.json and <name>.bin: welded meshes, the static
boxes, and the poses of every moving geometry at every second recorded frame. With
--poses-only the run reuses the geometry of "scene" and stores the poses of every geometry.
"""

import json
import struct
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "apps/web/public/home/cell"
STRIDE = 2


def weld(vertices: list[float], indices: list[int]) -> tuple[list[float], list[int]]:
    seen: dict[tuple[int, int, int], int] = {}
    points: list[float] = []
    remap: list[int] = []
    for i in range(0, len(vertices), 3):
        key = tuple(round(v * 1e4) for v in vertices[i:i + 3])
        if key not in seen:
            seen[key] = len(points) // 3
            points.extend(vertices[i:i + 3])
        remap.append(seen[key])
    faces = [remap[i] for i in indices]
    kept = [faces[i:i + 3] for i in range(0, len(faces), 3)]
    return points, [v for tri in kept if len(set(tri)) == 3 for v in tri]


def main(source: str, name: str, poses_only: bool) -> None:
    data = json.loads(Path(source).read_text())
    frames = data["frames"][::STRIDE]
    if frames[-1] is not data["frames"][-1]:
        frames.append(data["frames"][-1])
    first = data["frames"][0]

    blob = bytearray()
    geometry = []
    moving = []
    for index, item in enumerate(data["geometry"]):
        entry = {"type": item["type"], "size": item["size"], "rgba": item["rgba"], "body": item.get("body_id", 0)}
        if item["type"] == "mesh" and not poses_only:
            points, faces = weld(item["vertices"], item["indices"])
            wide = len(points) // 3 > 65535
            entry["positions"] = [len(blob), len(points)]
            blob += struct.pack(f"<{len(points)}f", *points)
            while len(blob) % 4:
                blob += b"\0"
            entry["indices"] = [len(blob), len(faces), 4 if wide else 2]
            blob += struct.pack(f"<{len(faces)}{'I' if wide else 'H'}", *faces)
            while len(blob) % 4:
                blob += b"\0"
        start = [first["positions"][index * 3:index * 3 + 3], first["quaternions"][index * 4:index * 4 + 4]]
        entry["pose"] = start[0] + start[1]
        if poses_only or any(f["positions"][index * 3:index * 3 + 3] != start[0] or f["quaternions"][index * 4:index * 4 + 4] != start[1]
               for f in data["frames"]):
            entry["track"] = len(moving)
            moving.append(index)
        geometry.append(entry)

    track_offset = len(blob)
    for frame in frames:
        for index in moving:
            blob += struct.pack("<7f", *frame["positions"][index * 3:index * 3 + 3], *frame["quaternions"][index * 4:index * 4 + 4])

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.bin").write_bytes(bytes(blob))
    (OUT / f"{name}.json").write_text(json.dumps({
        "scenario": data["scenario_id"], "status": data["status"], "diagnostic": data.get("diagnostic"),
        **({} if poses_only else {"geometry": geometry}),
        "tracks": {"offset": track_offset, "count": len(moving), "ids": moving},
        "frames": [{"t": round(f["t"], 3), "step": f["step"]} for f in frames],
    }, separators=(",", ":")))
    print(f"{len(geometry)} geometries, {len(moving)} moving, {len(frames)} frames, {len(blob) / 1e6:.2f} MB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--poses-only" in sys.argv[3:])
