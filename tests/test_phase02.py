import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.api.main import app
from backend.app.infra.cad_runner import run_cad
from backend.app.infra.settings import ClaudeSettings, ServiceSettings


def test_settings_are_typed_and_independent(tmp_path, monkeypatch):
    for key in ("CLAUDE_API_KEY", "CLAUDE_API_MODEL", "CLAUDE_API_MAX_TOKENS"):
        monkeypatch.delenv(key, raising=False)
    env = tmp_path / ".env"
    env.write_text(
        "CLAUDE_API_KEY=fake-credential\nCLAUDE_API_MODEL=test-model\n"
        "CLAUDE_API_MAX_TOKENS=47\nSEMVEC_EMBED_DIMENSION=384\n"
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    settings = ClaudeSettings(_env_file=env)
    assert (settings.model, settings.max_tokens) == ("test-model", 47)
    assert "fake-credential" not in repr(settings)
    assert ServiceSettings(_env_file=env).data_dir.is_absolute()
    monkeypatch.setenv("CLAUDE_API_MAX_TOKENS", "0")
    with pytest.raises(ValidationError):
        ClaudeSettings(_env_file=env)


def test_api_health():
    assert TestClient(app).get("/api/v1/health").json() == {"status": "ok"}


def test_cad_args_isolate_the_runner(tmp_path, monkeypatch):
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    output_dir.mkdir()

    def run(command, **kwargs):
        assert "--network=none" in command
        assert "--read-only" in command
        assert "--user=1000:1000" in command
        assert f"type=bind,src={input_dir.resolve()},target=/input,ro" in command
        assert f"type=bind,src={output_dir.resolve()},target=/output,rw" in command
        assert command[-1] == "/input/test.py"
        assert kwargs["timeout"] == 120
        return None

    monkeypatch.setattr("subprocess.run", run)
    run_cad(input_dir, output_dir, "test.py")
