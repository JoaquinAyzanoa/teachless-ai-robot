"""Launch isolated CAD processes on the local Podman machine."""

import asyncio
import subprocess
from pathlib import Path
from uuid import uuid4

CAD_IMAGE = "teachless-cad:local"


def arguments(input_dir: Path, output_dir: Path, script: str) -> tuple[str, list[str]]:
    input_dir = input_dir.resolve(strict=True)
    output_dir = output_dir.resolve(strict=True)
    if not input_dir.is_dir() or not output_dir.is_dir():
        raise ValueError("CAD mounts must be directories")
    if input_dir == output_dir or input_dir in output_dir.parents or output_dir in input_dir.parents:
        raise ValueError("CAD input and output mounts must be disjoint")
    if Path(script).name != script or not script.endswith(".py"):
        raise ValueError("CAD entry point must be a Python file in the input mount")
    name = f"teachless-cad-{uuid4().hex}"
    command = [
        "podman", "run", "--rm", "--name", name, "--pull=never",
        "--network=none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--userns=keep-id:uid=1000,gid=1000",
        "--user=1000:1000", "--memory=2g", "--pids-limit=128", "--cpus=2",
        "--tmpfs=/tmp:rw,size=128m",
        "--mount", f"type=bind,src={input_dir},target=/input,ro",
        "--mount", f"type=bind,src={output_dir},target=/output,rw",
        CAD_IMAGE, f"/input/{script}",
    ]
    return name, command


def run_cad(
    input_dir: Path, output_dir: Path, script: str, *, timeout: float = 120,
) -> subprocess.CompletedProcess[str]:
    name, command = arguments(input_dir, output_dir, script)
    try:
        return subprocess.run(command, timeout=timeout, check=True, capture_output=True, text=True)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        subprocess.run(["podman", "rm", "-f", name], capture_output=True, timeout=10)
        raise


async def run_cad_async(input_dir: Path, output_dir: Path, script: str, timeout: float = 120):
    name, command = arguments(input_dir, output_dir, script)
    with (output_dir.parent / f"{script}.log").open("wb") as log:
        process = await asyncio.create_subprocess_exec(*command, stdout=log, stderr=log)
        try:
            code = await asyncio.wait_for(process.wait(), timeout)
        except (asyncio.CancelledError, TimeoutError):
            terminate = await asyncio.create_subprocess_exec(
                "podman", "rm", "-f", name,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(terminate.wait(), 10)
            except TimeoutError:
                terminate.kill()
            if process.returncode is None:
                process.kill()
            await process.wait()
            raise
        if code:
            raise ValueError(f"CAD runner exited with code {code}")
