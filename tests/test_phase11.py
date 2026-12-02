import asyncio
import json
import subprocess
import xml.etree.ElementTree as ET

import pytest

from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.jobs import Job
from backend.app.tools.drawing import generate_drawing


def test_section_dimensions_reference_the_actual_two_holes(tmp_path):
    try:
        if subprocess.run(["podman", "image", "exists", "teachless-cad:local"],
                          capture_output=True, timeout=4).returncode:
            pytest.skip("Podman CAD image is unavailable")
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Podman CAD image is unavailable")
    store = ArtifactStore(tmp_path)
    job = Job("job", "session", None, 1, "test", {})
    step = ROOT / "fixtures/parts/housing/housing.step"
    svg, metadata = asyncio.run(generate_drawing(store, job, step, "r1"))
    var = json.loads(store.path(metadata.path).read_text())
    ids = {node.get("id") for node in ET.parse(store.path(svg.path)).getroot().iter()}
    diameters = [d for d in var["dimensions"] if d["parameter_id"] == "diameter"]
    assert {d["view_id"] for d in diameters} == {"section-1", "section-2"}
    assert [d["center_mm"][0] for d in diameters] == pytest.approx((25, 75))
    assert all(d["value_mm"] == pytest.approx(8) and d["dimension_id"] in ids for d in diameters)
    assert all(f"inspect-{d['dimension_id']}" in ids for d in diameters)
    assert var["revision_id"] == svg.revision
