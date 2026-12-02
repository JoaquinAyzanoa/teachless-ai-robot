import json
from pathlib import Path
import subprocess

import pytest

from backend.app.infra.cad_runner import run_cad

ROOT = Path(__file__).resolve().parents[1]


def test_import_millimetres_inches_multiple_and_truncated(tmp_path):
    try:
        podman = subprocess.run(
            ["podman", "image", "exists", "teachless-cad:local"], capture_output=True, timeout=4,
        )
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Podman CAD image is unavailable")
    if podman.returncode:
        pytest.skip("Run scripts/setup before running the STEP integration test")
    inputs = tmp_path / "input"
    outputs = tmp_path / "output"
    inputs.mkdir()
    outputs.mkdir()
    (inputs / "import_step.py").write_bytes((ROOT / "runners/cad/import_step.py").read_bytes())
    (inputs / "sources.py").write_text("""
import json
from pathlib import Path
import cadquery as cq
from import_step import read_one_solid, mesh

out = Path('/output')
part = cq.Workplane("XY").box(1, 2, 3)
cq.exporters.export(part, str(out/'inch.step'), unit='INCH', outputUnit='INCH')
reloaded, unit = read_one_solid(out/'inch.step')
box = reloaded.BoundingBox()
assert abs(box.xlen - 25.4) < 1e-6
assert 'inch' in unit
surface = mesh(reloaded, .2)
assert len(surface['faces']) == 6
assert max(surface['indices']) < len(surface['vertices']) // 3
multi = cq.Assembly()
multi.add(part, name='piece-one')
multi.add(part, name='piece-two', loc=cq.Location(cq.Vector(8,0,0)))
multi.export(str(out/'multi.step'))
try:
    read_one_solid(out/'multi.step')
except ValueError as exc:
    assert 'individual STEP' in str(exc)
else:
    raise AssertionError('Multiple occurrences were accepted')
(out/'truncated.step').write_text('ISO-10303-21;')
try:
    read_one_solid(out/'truncated.step')
except ValueError:
    pass
else:
    raise AssertionError('Truncated file was accepted')
(out/'result.json').write_text(json.dumps({'mm':box.xlen,'unit':unit}))
""")
    try:
        run_cad(inputs, outputs, "sources.py")
    except subprocess.CalledProcessError as error:
        pytest.fail(error.stderr or error.stdout)
    assert json.loads((outputs / "result.json").read_text())["mm"] == pytest.approx(25.4)
