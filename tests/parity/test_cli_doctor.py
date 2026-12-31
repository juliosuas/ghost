"""Doctor exposure gates stay fail-closed on the public CLI."""

from __future__ import annotations

from tests.parity.conftest import load_json_output, run_cli

SECURE_ENV = {
    "GHOST_SECRET_KEY": "parity-test-secret-not-a-default",
    "GHOST_API_TOKEN": "parity-test-api-token",
    "GHOST_HOST": "127.0.0.1",
}


def _check(payload: dict, name: str) -> dict:
    return next(item for item in payload["checks"] if item["name"] == name)


def test_doctor_json_fails_closed_when_secret_and_token_are_missing(ghost_home):
    result = run_cli(
        ["doctor", "--json"],
        home=ghost_home,
        extra_env={"GHOST_SECRET_KEY": None, "GHOST_API_TOKEN": None, "GHOST_HOST": None},
    )
    assert result.returncode == 1
    payload = load_json_output(result)
    assert payload["ok"] is False
    assert payload["error_count"] >= 2
    assert _check(payload, "GHOST_SECRET_KEY")["ok"] is False
    assert _check(payload, "GHOST_API_TOKEN")["ok"] is False
    assert _check(payload, "GHOST_HOST")["ok"] is True


def test_doctor_rejects_insecure_secret_default(ghost_home):
    env = dict(SECURE_ENV)
    env["GHOST_SECRET_KEY"] = "ghost-dev-key"
    result = run_cli(["doctor", "--json"], home=ghost_home, extra_env=env)
    assert result.returncode == 1
    payload = load_json_output(result)
    assert payload["ok"] is False
    assert _check(payload, "GHOST_SECRET_KEY")["ok"] is False


def test_doctor_rejects_public_bind_host(ghost_home):
    env = dict(SECURE_ENV)
    env["GHOST_HOST"] = "0.0.0.0"
    result = run_cli(["doctor", "--json"], home=ghost_home, extra_env=env)
    assert result.returncode == 1
    payload = load_json_output(result)
    assert payload["ok"] is False
    host = _check(payload, "GHOST_HOST")
    assert host["ok"] is False
    assert "0.0.0.0" in host["detail"]


def test_doctor_json_passes_with_loopback_secret_and_token(ghost_home):
    result = run_cli(["doctor", "--json"], home=ghost_home, extra_env=SECURE_ENV)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = load_json_output(result)
    assert payload["ok"] is True
    assert payload["error_count"] == 0
    assert _check(payload, "GHOST_SECRET_KEY")["ok"] is True
    assert _check(payload, "GHOST_HOST")["ok"] is True
    assert _check(payload, "GHOST_API_TOKEN")["ok"] is True


def test_doctor_rejects_open_cors_wildcard(ghost_home):
    env = dict(SECURE_ENV)
    env["GHOST_CORS_ORIGINS"] = "*"
    result = run_cli(["doctor", "--json"], home=ghost_home, extra_env=env)
    assert result.returncode == 1
    payload = load_json_output(result)
    assert payload["ok"] is False
    cors = _check(payload, "CORS policy")
    assert cors["ok"] is False
    assert "*" in cors["detail"]
