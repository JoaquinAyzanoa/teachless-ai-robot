import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


@dataclass(frozen=True)
class Artifact:
    id: str
    revision: str
    kind: str
    digest: str
    path: str


class ArtifactStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def attempt_dir(self, job_id: str, attempt: int) -> Path:
        name = f"{job_id}-{attempt}"
        if Path(name).name != name or attempt < 1:
            raise ValueError("Invalid attempt identifier")
        path = self.root / "jobs" / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def seal(self, source: Path, revision: str, kind: str) -> Artifact:
        source = source.absolute()
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(self.root):
            raise ValueError("Artifact must be a regular file in the data directory")
        artifact_id = uuid4().hex
        target = self.root / "artifacts" / artifact_id / source.name
        target.parent.mkdir(parents=True)
        with source.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        os.replace(source, target)
        return Artifact(artifact_id, revision, kind, digest, str(target.relative_to(self.root)))

    def path(self, stored: str) -> Path:
        path = (self.root / stored).resolve(strict=True)
        if not path.is_relative_to(self.root / "artifacts") or not path.is_file():
            raise ValueError("Invalid stored artifact")
        return path
