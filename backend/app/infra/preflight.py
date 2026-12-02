"""Verify dependencies and configured integrations during setup."""

import tempfile
from pathlib import Path

import mink
import mujoco
from anthropic import Anthropic
from semvec import SemvecConfig, SemvecState
from sentence_transformers import SentenceTransformer

from backend.app.infra.cad_runner import run_cad
from backend.app.infra.settings import ClaudeSettings, SemvecSettings


def main() -> None:
    claude = ClaudeSettings()
    with Anthropic(api_key=claude.api_key.get_secret_value(), timeout=45) as client:
        with client.messages.stream(
            model=claude.model, max_tokens=claude.max_tokens,
            messages=[{"role": "user", "content": "Reply only: OK"}],
        ) as stream:
            stream.get_final_message()
    print(f"Claude access verified for {claude.model}")
    memory = SemvecSettings()
    encoder = SentenceTransformer(memory.embed_model, device=memory.embed_device)
    vectors = encoder.encode(["reference face", "grasp center"])
    if vectors.shape != (2, memory.embed_dimension):
        raise RuntimeError("Embedding model dimension does not match SEMVEC_EMBED_DIMENSION")
    state = SemvecState(
        config=SemvecConfig(
            dimension=memory.embed_dimension, short_term_size=memory.short_term_size,
            medium_term_size=memory.medium_term_size, long_term_size=memory.long_term_size,
        ),
        license_key=memory.license_key.get_secret_value(),
    )
    state.inject_memory(vectors[0], "reference face", "short_term", id="setup-probe")
    if not any(item.id == "setup-probe" for item in state.get_all_memories_flat()):
        raise RuntimeError("Semvec did not retain the setup observation")
    model = mujoco.MjModel.from_xml_string(
        '<mujoco><worldbody><body><joint/><geom type="sphere" size=".1"/></body></worldbody></mujoco>'
    )
    mink.Configuration(model)
    with tempfile.TemporaryDirectory(prefix="cad-check-") as directory:
        root = Path(directory)
        input_dir, output_dir = root / "input", root / "output"
        input_dir.mkdir()
        output_dir.mkdir()
        (input_dir / "check.py").write_text(
            'import cadquery as cq\n'
            'shape = cq.Workplane("XY").box(1, 2, 3)\n'
            'cq.exporters.export(shape, "/output/box.step")\n'
            'assert len(cq.importers.importStep("/output/box.step").solids().vals()) == 1\n'
        )
        run_cad(input_dir, output_dir, "check.py")
        if not (output_dir / "box.step").is_file():
            raise RuntimeError("Podman CAD runner did not export its STEP")
    print("Embedding, MuJoCo, mink and CAD setup verified")


if __name__ == "__main__":
    main()
