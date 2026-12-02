"""Generate or check the public v1 schema artifacts."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from backend.app.domain.geometry import Pose
from backend.app.domain.program import ProgramV1
from backend.app.domain.revisions import PartRevision
from backend.app.domain.selection import EDIT_COMMAND

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = {
    "pose": Pose.model_json_schema,
    "program": ProgramV1.model_json_schema,
    "part-revision": PartRevision.model_json_schema,
    "edit-command": EDIT_COMMAND.json_schema,
}


def export(check: bool) -> None:
    for name, schema in SCHEMAS.items():
        content = json.dumps(schema(), indent=2, sort_keys=True) + "\n"
        source = ROOT / f"contracts/v1/{name}.schema.json"
        types = ROOT / f"apps/web/src/contracts/{name}.ts"
        if check:
            if source.read_text() != content:
                raise ValueError(f"{source.name} is stale")
        else:
            source.write_text(content)
        with tempfile.TemporaryDirectory() as directory:
            generated = Path(directory) / "types.ts"
            subprocess.run(
                ["node", str(ROOT / "node_modules/json-schema-to-typescript/dist/src/cli.js"),
                 str(source), str(generated)], check=True,
            )
            if check:
                if generated.read_text() != types.read_text():
                    raise ValueError(f"{types.name} is stale")
            else:
                types.write_text(generated.read_text())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    export(parser.parse_args().check)
