"""Doctor exposure gates and JSON summary shape."""

from __future__ import annotations

from ghost.doctor import has_error, run_doctor_checks, summarize_doctor_checks
from ghost.runtime import build_runtime

SECURE = {
    "GHOST_SECRET_KEY": "unit-test-secret-not-a-default",
    "GHOST_API_TOKEN": "unit-test-api-token",
    "GHOST_HOST": "127.0.0.1",
}


def _runtime(tmp_path, extra: dict[str, str] | None = None):
    environ = {"GHOST_HOME": str(tmp_path / "home")}
    if extra:
        environ.update(extra)
    return build_runtime(environ), environ


def _check(checks, name: str):
    return next(item for item in checks if item.name == name)


def test_missing_secret_and_token_fail_closed(tmp_path):
    runtime, environ = _runtime(tmp_path)
    checks = run_doctor_checks(runtime, environ)
    summary = summarize_doctor_checks(checks)
    assert _check(checks, "GHOST_SECRET_KEY").ok is False
    assert "missing" in _check(checks, "GHOST_SECRET_KEY").detail
    assert _check(checks, "GHOST_API_TOKEN").ok is False
    assert "empty" in _check(checks, "GHOST_API_TOKEN").detail
    assert _check(checks, "GHOST_HOST").ok is True
    assert "unset" in _check(checks, "GHOST_HOST").detail
    assert has_error(checks) is True
    assert summary.ok is False
    assert summary.error_count >= 2
    payload = summary.to_dict()
    assert set(payload) == {"ok", "error_count", "warning_count", "checks"}
    assert set(payload["checks"][0]) == {"name", "ok", "detail", "severity"}


def test_insecure_secret_fails(tmp_path):
    extra = dict(SECURE)
    extra["GHOST_SECRET_KEY"] = "ghost-dev-key"
    runtime, environ = _runtime(tmp_path, extra)
    secret = _check(run_doctor_checks(runtime, environ), "GHOST_SECRET_KEY")
    assert secret.ok is False
    assert "insecure" in secret.detail


def test_short_secret_warns(tmp_path):
    extra = dict(SECURE)
    extra["GHOST_SECRET_KEY"] = "short-secret"
    runtime, environ = _runtime(tmp_path, extra)
    secret = _check(run_doctor_checks(runtime, environ), "GHOST_SECRET_KEY")
    assert secret.ok is False
    assert secret.severity == "warn"


def test_public_host_fails(tmp_path):
    extra = dict(SECURE)
    extra["GHOST_HOST"] = "0.0.0.0"
    runtime, environ = _runtime(tmp_path, extra)
    host = _check(run_doctor_checks(runtime, environ), "GHOST_HOST")
    assert host.ok is False
    assert "0.0.0.0" in host.detail


def test_secure_env_passes(tmp_path):
    runtime, environ = _runtime(tmp_path, SECURE)
    checks = run_doctor_checks(runtime, environ)
    summary = summarize_doctor_checks(checks)
    assert _check(checks, "GHOST_SECRET_KEY").ok is True
    assert _check(checks, "database").ok is True
    assert has_error(checks) is False
    assert summary.ok is True
    names = [check.name for check in checks]
    assert names[:4] == ["database", "GHOST_SECRET_KEY", "GHOST_HOST", "GHOST_API_TOKEN"]


def test_open_cors_wildcard_fails_closed(tmp_path):
    extra = dict(SECURE)
    extra["GHOST_CORS_ORIGINS"] = "*"
    runtime, environ = _runtime(tmp_path, extra)
    checks = run_doctor_checks(runtime, environ)
    cors = _check(checks, "CORS policy")
    assert cors.ok is False
    assert cors.severity == "error"
    assert "*" in cors.detail
    assert has_error(checks) is True


def test_non_loopback_cors_origin_fails_closed(tmp_path):
    extra = dict(SECURE)
    extra["GHOST_CORS_ORIGINS"] = "http://127.0.0.1:5000,https://evil.example"
    runtime, environ = _runtime(tmp_path, extra)
    checks = run_doctor_checks(runtime, environ)
    cors = _check(checks, "CORS policy")
    assert cors.ok is False
    assert "https://evil.example" in cors.detail
    assert has_error(checks) is True


def test_loopback_cors_origins_pass(tmp_path):
    extra = dict(SECURE)
    extra["GHOST_CORS_ORIGINS"] = "http://127.0.0.1:5000,http://localhost:5000"
    runtime, environ = _runtime(tmp_path, extra)
    checks = run_doctor_checks(runtime, environ)
    cors = _check(checks, "CORS policy")
    assert cors.ok is True
    assert has_error(checks) is False
