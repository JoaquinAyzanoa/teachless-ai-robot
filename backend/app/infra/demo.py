"""Start and supervise the services that belong to this checkout."""

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

from neo4j import GraphDatabase

from backend.app.infra.cad_runner import CAD_IMAGE
from backend.app.infra.settings import ROOT, ServiceSettings

NEO4J_IMAGE = (ROOT / "infra/neo4j/image").read_text().strip()
CONTAINER = "teachless-neo4j"
HEALTH_URL = "http://127.0.0.1:5173/api/v1/health"
BOLT_PORT = "127.0.0.1:7687:7687"


def check_http(instance_id: str) -> bool:
    with urlopen(HEALTH_URL, timeout=1) as response:
        return (
            response.headers["X-Teachless-Instance"] == instance_id
            and json.load(response)["status"] == "ok"
        )


def wait_until(label, ready, processes=(), timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for name, process in processes:
            if process.poll() is not None:
                raise RuntimeError(f"{name} exited with code {process.returncode}. See {name}.log")
        try:
            if ready():
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.25)
    raise RuntimeError(f"{label} did not become ready")


def podman(*args, check=True):
    return subprocess.run(
        ["podman", *args], check=check, capture_output=True, text=True, timeout=30
    )


def start_graph() -> bool:
    podman("info")
    for image in (NEO4J_IMAGE, CAD_IMAGE):
        if podman("image", "exists", image, check=False).returncode:
            raise RuntimeError(f"Image {image} is missing. Run ./scripts/setup")
    if podman("container", "exists", CONTAINER, check=False).returncode != 0:
        podman(
            "run", "-d", "--name", CONTAINER, "--publish", BOLT_PORT,
            "--volume", "teachless-neo4j-data:/data", "--env", "NEO4J_AUTH=none", NEO4J_IMAGE,
        )
    elif podman("inspect", "--format", "{{.State.Running}}", CONTAINER).stdout.strip() == "true":
        return False
    else:
        podman("start", CONTAINER)
    return True


def wait_for_graph(uri: str) -> None:
    with GraphDatabase.driver(uri, auth=None, connection_timeout=1) as driver:
        def ready():
            try:
                driver.verify_connectivity()
            except Exception:
                return False
            return True

        wait_until("Neo4j Bolt", ready)


def stop_processes(processes) -> None:
    for _, process in reversed(processes):
        if process.poll() is None:
            process.terminate()
    for _, process in reversed(processes):
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def launch(data_dir: Path, *, graph: bool, browser: bool) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / "demo.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            def existing_ready():
                lock.seek(0)
                instance = lock.read().strip()
                return bool(instance) and check_http(instance)

            wait_until("Existing demo", existing_ready)
            print("Demo already running", flush=True)
            return
        instance = uuid4().hex
        lock.seek(0)
        lock.truncate()
        lock.write(instance)
        lock.flush()
        heartbeat = data_dir / "worker-heartbeat"
        heartbeat.unlink(missing_ok=True)
        environment = dict(
            os.environ, TEACHLESS_DATA_DIR=str(data_dir), TEACHLESS_INSTANCE_ID=instance
        )
        commands = [
            ("api", [sys.executable, "-m", "uvicorn", "backend.app.api.main:app",
                     "--host", "127.0.0.1", "--port", "8000"]),
            ("worker", [sys.executable, "-m", "backend.app.worker"]),
            ("web", ["node", str(ROOT / "node_modules/vite/bin/vite.js"), str(ROOT / "apps/web"),
                     "--host", "127.0.0.1", "--port", "5173", "--strictPort"]),
        ]
        processes = []
        graph_started = False
        try:
            if graph:
                graph_started = start_graph()
                wait_for_graph(ServiceSettings().bolt_uri)
            for name, command in commands:
                child_env = environment
                if name == "worker" and not graph:
                    child_env = dict(
                        environment, CLAUDE_API_KEY="test", CLAUDE_API_MODEL="test",
                        CLAUDE_API_MAX_TOKENS="100", SEMVEC_EMBED_MODEL="test",
                        SEMVEC_EMBED_DIMENSION="384", SEMVEC_EMBED_DEVICE="cpu",
                        SEMVEC_SHORT_TERM_SIZE="30", SEMVEC_MEDIUM_TERM_SIZE="100",
                        SEMVEC_LONG_TERM_SIZE="400", SEMVEC_LICENSE_KEY="test",
                    )
                with (data_dir / f"{name}.log").open("ab") as log:
                    processes.append((name, subprocess.Popen(
                        command, cwd=ROOT, env=child_env, stdout=log,
                        stderr=subprocess.STDOUT,
                    )))
            wait_until("API and web", lambda: check_http(instance), processes)
            wait_until("Worker heartbeat", heartbeat.exists, processes)
            url = "http://127.0.0.1:5173"
            print(f"Demo ready at {url}", flush=True)
            if browser:
                subprocess.run(["open", url], check=False)
            while all(process.poll() is None for _, process in processes):
                time.sleep(0.25)
            failed = next(name for name, process in processes if process.poll() is not None)
            raise RuntimeError(f"{failed} stopped. See {data_dir / (failed + '.log')}")
        finally:
            try:
                stop_processes(processes)
            finally:
                if graph_started:
                    podman("stop", "--time", "25", CONTAINER, check=False)


def interrupt(signum, frame):
    raise KeyboardInterrupt


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, interrupt)
    try:
        if args.test:
            with tempfile.TemporaryDirectory(prefix="teachless-test-") as directory:
                launch(Path(directory), graph=False, browser=False)
        else:
            launch(ServiceSettings().data_dir, graph=True, browser=not args.no_browser)
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print(f"Demo startup: {error}", file=sys.stderr)
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            print(error.stderr.strip(), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
