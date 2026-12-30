"""Infra/security defaults for the local Flask API and config."""

from pathlib import Path

import pytest

from ghost.api import create_app
from ghost.config import (
    INSECURE_SECRET_DEFAULTS,
    is_insecure_secret_key,
    parse_config,
    validate_api_token,
    validate_flask_runtime,
    validate_secret_key,
)
from ghost.doctor import has_error, run_doctor_checks
from ghost.runtime import build_runtime
from tests.support import case_payload

_TEST_API_TOKEN = "test-api-token-not-for-production"
_TEST_SECRET = "test-secret-not-a-default"


def _runtime(tmp_path, **extra):
    environ = {
        "GHOST_HOME": str(tmp_path / "home"),
        "GHOST_SECRET_KEY": _TEST_SECRET,
        "GHOST_API_TOKEN": _TEST_API_TOKEN,
        "GHOST_DEBUG": "false",
        "GHOST_HOST": "127.0.0.1",
        "GHOST_PORT": "5000",
    }
    environ.update(extra)
    return build_runtime(environ, cwd=tmp_path)


@pytest.fixture
def api_client(tmp_path):
    runtime = _runtime(tmp_path)
    client = create_app(runtime).test_client()
    client.ghost_runtime = runtime  # type: ignore[attr-defined]
    return client


class TestHostAndSecretDefaults:
    def test_host_defaults_to_loopback(self):
        cfg = parse_config({})
        assert cfg.host == "127.0.0.1"

    def test_secret_key_does_not_soft_default_to_dev_key(self):
        cfg = parse_config({})
        assert cfg.secret_key == ""
        assert cfg.secret_key != "ghost-dev-key"

    def test_insecure_secret_key_detection(self):
        assert is_insecure_secret_key(None) is True
        assert is_insecure_secret_key("") is True
        assert is_insecure_secret_key("   ") is True
        assert is_insecure_secret_key("ghost-dev-key") is True
        assert is_insecure_secret_key("GHOST-DEV-KEY") is True
        assert is_insecure_secret_key("change-this-to-a-random-string") is True
        assert is_insecure_secret_key("a-long-random-secret") is False

    def test_insecure_secret_rejected_outside_debug(self):
        with pytest.raises(ValueError, match="GHOST_SECRET_KEY"):
            validate_secret_key("ghost-dev-key", debug=False)
        with pytest.raises(ValueError, match="GHOST_SECRET_KEY"):
            validate_secret_key("", debug=False)

    def test_insecure_secret_allowed_in_debug(self):
        validate_secret_key("ghost-dev-key", debug=True)
        validate_secret_key("", debug=True)

    def test_flask_runtime_requires_api_token(self):
        cfg = parse_config({"GHOST_DEBUG": "true", "GHOST_SECRET_KEY": "", "GHOST_API_TOKEN": ""})
        with pytest.raises(ValueError, match="GHOST_API_TOKEN"):
            validate_flask_runtime(cfg)

    def test_flask_runtime_rejects_insecure_secret_when_not_debug(self):
        cfg = parse_config({"GHOST_DEBUG": "false", "GHOST_SECRET_KEY": "ghost-dev-key", "GHOST_API_TOKEN": "ok-token"})
        with pytest.raises(ValueError, match="GHOST_SECRET_KEY"):
            validate_flask_runtime(cfg)

    def test_flask_runtime_accepts_non_debug_with_real_secrets(self):
        cfg = parse_config(
            {
                "GHOST_DEBUG": "false",
                "GHOST_SECRET_KEY": "not-a-placeholder-secret",
                "GHOST_API_TOKEN": "ok-token",
            }
        )
        validate_flask_runtime(cfg)
        validate_api_token("ok-token")


class TestApiTokenAndCors:
    def test_health_is_public(self, api_client):
        response = api_client.get("/api/health")
        assert response.status_code == 200
        assert response.get_json()["status"] == "ok"

    def test_list_investigations_unauthorized_without_token(self, api_client):
        response = api_client.get("/api/investigations")
        assert response.status_code == 401
        assert response.get_json()["error"] == "unauthorized"

    def test_get_investigation_unauthorized_without_token(self, api_client):
        payload = case_payload(id="user-case", target="johndoe")
        api_client.ghost_runtime.store.save_case(payload)
        response = api_client.get("/api/investigation/user-case")
        assert response.status_code == 401

    def test_investigate_unauthorized_without_token(self, api_client):
        response = api_client.post(
            "/api/investigate",
            json={"target": "johndoe", "input_type": "username", "authorized_use": True},
        )
        assert response.status_code == 401

    def test_wrong_token_is_unauthorized(self, api_client):
        response = api_client.get(
            "/api/investigations",
            headers={"X-Ghost-Token": "wrong-token"},
        )
        assert response.status_code == 401

    def test_non_ascii_token_is_unauthorized(self, api_client):
        for token in ("tökën", "\ud800"):
            response = api_client.get(
                "/api/investigations",
                headers={"X-Ghost-Token": token},
            )
            assert response.status_code == 401
            assert response.get_json()["error"] == "unauthorized"

    def test_valid_token_still_passes(self, api_client):
        response = api_client.get(
            "/api/investigations",
            headers={"X-Ghost-Token": _TEST_API_TOKEN},
        )
        assert response.status_code == 200
        assert response.get_json() == []

    def test_x_ghost_token_allows_read(self, api_client):
        response = api_client.get(
            "/api/investigations",
            headers={"X-Ghost-Token": _TEST_API_TOKEN},
        )
        assert response.status_code == 200
        assert response.get_json() == []

    def test_bearer_token_allows_read(self, api_client):
        response = api_client.get(
            "/api/investigations",
            headers={"Authorization": f"Bearer {_TEST_API_TOKEN}"},
        )
        assert response.status_code == 200

    def test_investigation_pii_requires_token(self, api_client):
        payload = case_payload(
            id="secret-case",
            target="secret-target",
            input_type="email",
            scope="self-audit",
            authorized_use=True,
        )
        api_client.ghost_runtime.store.save_case(payload)

        denied = api_client.get("/api/investigation/secret-case")
        assert denied.status_code == 401

        allowed = api_client.get(
            "/api/investigation/secret-case",
            headers={"X-Ghost-Token": _TEST_API_TOKEN},
        )
        assert allowed.status_code == 200
        assert allowed.get_json()["target"] == "secret-target"

    def test_graph_requires_token(self, api_client):
        api_client.ghost_runtime.store.save_case(case_payload(id="graph-case", target="graphtarget"))
        denied = api_client.get("/api/investigation/graph-case/graph")
        assert denied.status_code == 401

    def test_cors_is_not_wildcard(self, api_client):
        response = api_client.get(
            "/api/investigations",
            headers={
                "X-Ghost-Token": _TEST_API_TOKEN,
                "Origin": "https://evil.example",
            },
        )
        allow = response.headers.get("Access-Control-Allow-Origin")
        assert allow != "*"
        assert allow != "https://evil.example"

    def test_cors_allows_localhost(self, api_client):
        response = api_client.get(
            "/api/investigations",
            headers={
                "X-Ghost-Token": _TEST_API_TOKEN,
                "Origin": "http://127.0.0.1:5000",
            },
        )
        assert response.headers.get("Access-Control-Allow-Origin") == "http://127.0.0.1:5000"

    def test_missing_api_token_config_fails_closed(self, tmp_path):
        runtime = _runtime(tmp_path, GHOST_API_TOKEN="")
        client = create_app(runtime).test_client()
        response = client.get(
            "/api/investigations",
            headers={"X-Ghost-Token": "anything"},
        )
        assert response.status_code == 401


class TestApiRateLimit:
    def test_rate_limit_config_is_enforced(self, tmp_path):
        runtime = _runtime(tmp_path, RATE_LIMIT_REQUESTS="1", RATE_LIMIT_PERIOD="60")
        client = create_app(runtime).test_client()
        headers = {"X-Ghost-Token": _TEST_API_TOKEN}

        first = client.get("/api/investigations", headers=headers)
        second = client.get("/api/investigations", headers=headers)

        assert first.status_code == 200
        assert second.status_code == 429
        assert second.get_json()["error"] == "rate limit exceeded"

    def test_health_is_not_rate_limited(self, tmp_path):
        runtime = _runtime(tmp_path, RATE_LIMIT_REQUESTS="1", RATE_LIMIT_PERIOD="60")
        client = create_app(runtime).test_client()

        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health").status_code == 200


class TestSharedInsecureSecretBlacklist:
    @pytest.mark.parametrize(
        "secret",
        sorted(INSECURE_SECRET_DEFAULTS) + ["GHOST-DEV-KEY", "ChangeMe", "SECRET", "", "   "],
    )
    def test_doctor_and_runtime_agree_on_insecure_values(self, monkeypatch, tmp_path, secret):
        assert is_insecure_secret_key(secret) is True

        cfg = parse_config({"GHOST_DEBUG": "false", "GHOST_SECRET_KEY": secret, "GHOST_API_TOKEN": "ok-token"})
        with pytest.raises(ValueError, match="GHOST_SECRET_KEY"):
            validate_flask_runtime(cfg)

        environ = {
            "GHOST_HOME": str(tmp_path / "home"),
            "GHOST_SECRET_KEY": secret,
            "GHOST_API_TOKEN": "unit-test-api-token",
        }
        runtime = build_runtime(environ, cwd=tmp_path)
        checks = run_doctor_checks(runtime, environ)
        found = next(item for item in checks if item.name == "GHOST_SECRET_KEY")
        assert found.ok is False
        assert found.severity == "error"
        assert has_error(checks) is True

    def test_short_key_warns_in_doctor_but_runtime_starts(self, monkeypatch, tmp_path):
        short = "short-key-12345"
        assert len(short) < 16
        assert is_insecure_secret_key(short) is False

        cfg = parse_config({"GHOST_DEBUG": "false", "GHOST_SECRET_KEY": short, "GHOST_API_TOKEN": "ok-token"})
        validate_flask_runtime(cfg)

        monkeypatch.setenv("GHOST_HOME", str(tmp_path / "home"))
        monkeypatch.setenv("GHOST_SECRET_KEY", short)
        monkeypatch.setenv("GHOST_API_TOKEN", "ok-token")
        monkeypatch.setenv("GHOST_HOST", "127.0.0.1")
        monkeypatch.setenv("GHOST_PORT", "5000")
        monkeypatch.setenv("GHOST_DEBUG", "false")
        started: dict = {}

        def _run(self, **kwargs):
            started.update(kwargs)
            started["secret_key"] = self.secret_key

        monkeypatch.setattr("flask.Flask.run", _run)
        from ghost.backend.server import main

        main()
        assert started["host"] == "127.0.0.1"
        assert started["secret_key"] == short

        environ = {
            "GHOST_HOME": str(tmp_path / "doctor-home"),
            "GHOST_SECRET_KEY": short,
            "GHOST_API_TOKEN": "unit-test-api-token",
            "GHOST_HOST": "127.0.0.1",
        }
        runtime = build_runtime(environ, cwd=tmp_path)
        checks = run_doctor_checks(runtime, environ)
        found = next(item for item in checks if item.name == "GHOST_SECRET_KEY")
        assert found.ok is False
        assert found.severity == "warn"
        assert "shorter than 16" in found.detail
        assert has_error(checks) is False
        summary_ok = not any(not item.ok and item.severity == "error" for item in checks)
        assert summary_ok is True


class TestEnvAndComposeDefaults:
    def test_env_example_uses_locked_names_and_loopback_host(self):
        text = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
        assert "GHOST_SECRET_KEY=" in text
        assert "GHOST_HOST=127.0.0.1" in text
        assert "GHOST_API_TOKEN=" in text
        assert "GHOST_HOST=0.0.0.0" not in text

    def test_compose_publishes_loopback_not_all_interfaces(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "docker-compose.yml").read_text(encoding="utf-8")
        dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
        assert "127.0.0.1:${GHOST_PORT:-5000}:${GHOST_PORT:-5000}" in text
        assert "127.0.0.1:${GHOST_PORT:-5000}:5000" not in text
        assert '"0.0.0.0:' not in text
        assert "urllib.request" in text
        assert "127.0.0.1:${GHOST_PORT:-5000}/api/health" in text
        assert 'GHOST_PORT: "${GHOST_PORT:-5000}"' in text
        assert not text.lstrip().startswith("version:")
        assert "127.0.0.1:5000/api/health" not in dockerfile
        assert "GHOST_PORT" in dockerfile

    def test_compose_volumes_match_runtime_data_paths(self):
        root = Path(__file__).resolve().parents[1]
        compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
        dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
        # Data lives under GHOST_HOME=/app/ghost, not the package tree.
        assert "ENV GHOST_HOME=/app/ghost" in dockerfile
        assert 'GHOST_HOME: "/app/ghost"' in compose
        assert "ghost_data:/app/ghost/data" in compose
        assert "ghost_investigations:/app/ghost/investigations" in compose
        assert "./data:" not in compose
        assert "./investigations:" not in compose
        assert ":/app/data" not in compose
        assert ":/app/investigations" not in compose
        assert "/app/ghost/data" in dockerfile
        assert "/app/ghost/investigations" in dockerfile
        assert 'user: "1000:1000"' in compose

    def test_dockerignore_excludes_env_databases_and_investigations(self):
        root = Path(__file__).resolve().parents[1]
        lines = [
            line.strip()
            for line in (root / ".dockerignore").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        assert ".env" in lines
        assert "*.db" in lines
        assert "investigations/" in lines
