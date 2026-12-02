"""Entry point for the local worker."""

import time

from backend.app.infra.settings import ClaudeSettings, SemvecSettings, ServiceSettings


def main() -> None:
    service = ServiceSettings()
    ClaudeSettings()
    SemvecSettings()
    service.data_dir.mkdir(parents=True, exist_ok=True)
    heartbeat = service.data_dir / "worker-heartbeat"
    while True:
        heartbeat.touch()
        time.sleep(1)


if __name__ == "__main__":
    main()
