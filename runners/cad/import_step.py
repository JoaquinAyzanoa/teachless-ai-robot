"""Read one STEP occurrence and export a revision-local display mesh."""

import json
from pathlib import Path

import cadquery as cq
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_ExtendedString
from OCP.TColStd import TColStd_SequenceOfAsciiString
from OCP.TDF import TDF_Label, TDF_LabelSequence
from OCP.TDocStd import TDocStd_Document
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool


def document_details(path):
    reader = STEPCAFControl_Reader()
    if int(reader.ReadFile(str(path))) != 1:
        raise ValueError("Invalid STEP file")
    length, angle, solid_angle = (TColStd_SequenceOfAsciiString() for _ in range(3))
    reader.Reader().FileUnits(length, angle, solid_angle)
    units = [length.Value(i).ToCString().strip().casefold() for i in range(1, length.Length() + 1)]
    document = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    if not reader.Transfer(document):
        raise ValueError("Could not import the STEP product structure")
    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    labels = TDF_LabelSequence()
    shape_tool.GetFreeShapes(labels)
    occurrences = 0

    def occurrence_count(label):
        referred = TDF_Label()
        if XCAFDoc_ShapeTool.GetReferredShape_s(label, referred):
            label = referred
        children = TDF_LabelSequence()
        XCAFDoc_ShapeTool.GetComponents_s(label, children)
        if children.Length() == 0:
            return 1
        return sum(occurrence_count(children.Value(i)) for i in range(1, children.Length() + 1))

    for i in range(1, labels.Length() + 1):
        occurrences += occurrence_count(labels.Value(i))
    return units, occurrences


def read_one_solid(path):
    units, occurrences = document_details(path)
    solids = cq.importers.importStep(str(path), unit="MM").solids().vals()
    if len(solids) != 1 or occurrences > 1:
        raise ValueError(
            f"Found {len(solids)} solids and {occurrences} product occurrences. Upload an individual STEP."
        )
    if not solids[0].isValid():
        raise ValueError("STEP contains an invalid solid")
    return solids[0], units


def mesh(solid, tolerance):
    vertices, indices, faces = [], [], []
    for index, face in enumerate(solid.Faces()):
        points, triangles = face.tessellate(tolerance)
        start = len(indices) // 3
        offset = len(vertices) // 3
        vertices.extend(axis for point in points for axis in point.toTuple())
        indices.extend(offset + i for triangle in triangles for i in triangle)
        faces.append({"face_id": f"face-{index}", "start": start, "count": len(triangles)})
    return {"vertices": vertices, "indices": indices, "faces": faces}


def main():
    request = json.loads(Path("/input/manifest.json").read_text())
    target = Path("/output/result.json")
    try:
        solid, units = read_one_solid(Path("/input/source.step"))
        bounds = solid.BoundingBox()
        result = {
            "schema_version": "mesh.v1", "revision_id": request["revision_id"],
            "tolerance_mm": 0.2, "step_units": units,
            "bounds_mm": [[bounds.xmin, bounds.ymin, bounds.zmin],
                          [bounds.xmax, bounds.ymax, bounds.zmax]],
            **mesh(solid, 0.2),
        }
    except (ValueError, RuntimeError) as error:
        result = {"error": str(error)}
    target.write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
