"""Flask API factory: token auth, CORS, rate limit, policy, and persistence."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ghost1.api import create_app
from ghost1.runtime import Runtime, build_runtime
from tests.ghost1.conftest import REPO_ROOT, SAMPLE_CASE, SAMPLE_CASE_ID
from tests.ghost1.fakes import FakeCollector, registry_for

API_TOKEN = "ghost1-test-api-token"
API_SECRET = "ghost1-test-secret-not-a-default"


def _environ(home: Path, **extra: str) -> dict[str, str]:
    env = {
        "GHOST_HOME": str(home),
        "GHOST_SECRET_KEY": API_SECRET,
        "GHOST_API_TOKEN": API_TOKEN,
        "GHOST_DEBUG": "false",
        "GHOST_HOST": "127.0.0.1",
        "GHOST_PORT": "5000",
        "OPENAI_API_KEY": "",
    }
    env.update(extra)
    return env


def _runtime(home: Path, cwd: Path, **extra: str) -> Runtime:
    runtime = build_runtime(_environ(home, **extra), cwd=cwd)
    runtime.collectors = registry_for(
        FakeCollector(
            "username",
            payload={
                "username": "demo_user",
                "platforms_checked": 1,
                "profiles": [
                    {
                        "platform": "Example",
                        "url": "https://profiles.example.com/demo_user",
                        "status": "found",
                    }
                ],
                "found_count": 1,
                "not_found_count": 0,
                "errors": [],
            },
        ),
        FakeCollector("email", payload={"email": "demo_user@example.com"}),
        FakeCollector("phone", payload={"phone": "+15555550100"}),
        FakeCollector("domain", payload={"domain": "example.com"}),
        FakeCollector("image", payload={"source": "demo.jpg"}),
        FakeCollector("geolocation", payload={"target": "example.com"}),
        FakeCollector("social", payload={"username": "demo_user", "profiles": []}, experimental=True),
        FakeCollector("darkweb", payload={"target": "demo_user"}, experimental=True),
    )
    return runtime


def _client(home: Path, cwd: Path, **extra: str):
    runtime = _runtime(home, cwd, **extra)
    app = create_app(runtime)
    client = app.test_client()
    client.ghost_runtime = runtime  # type: ignore[attr-defined]
    client.ghost_app = app  # type: ignore[attr-defined]
    return client


def _auth(token: str = API_TOKEN) -> dict[str, str]:
    return {"X-Ghost-Token": token}


def _wait_for_completion(client, case_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    detail = None
    while time.time() < deadline:
        response = client.get(f"/api/investigation/{case_id}", headers=_auth())
        assert response.status_code == 200
        detail = response.get_json()
        if detail["status"] != "running":
            return detail
        time.sleep(0.05)
    raise AssertionError(f"investigation {case_id} still running: {detail}")


def test_importing_api_modules_does_not_open_storage(tmp_path, monkeypatch):
    home = tmp_path / "api-import-home"
    monkeypatch.setenv("GHOST_HOME", str(home))
    import ghost1.api
    import ghost1.backend.server

    assert ghost1.api.create_app is not None
    assert ghost1.backend.server.main is not None
    assert not home.exists()
    assert not hasattr(ghost1.api, "app")


def test_health_is_public_and_not_rate_limited(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path, RATE_LIMIT_REQUESTS="1", RATE_LIMIT_PERIOD="60")
    first = client.get("/api/health")
    second = client.get("/api/health")
    assert first.status_code == 200
    assert first.get_json() == {"status": "ok"}
    assert second.status_code == 200


def test_case_routes_require_token(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    listed = client.get("/api/investigations")
    assert listed.status_code == 401
    assert listed.get_json() == {"error": "unauthorized"}
    assert client.get(f"/api/investigation/{SAMPLE_CASE_ID}").status_code == 401
    assert client.get(f"/api/investigation/{SAMPLE_CASE_ID}/graph").status_code == 401
    denied = client.post(
        "/api/investigate",
        json={"target": "demo_user", "input_type": "username", "authorized_use": True},
    )
    assert denied.status_code == 401


def test_wrong_and_non_ascii_tokens_are_unauthorized(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    wrong = client.get("/api/investigations", headers={"X-Ghost-Token": "wrong-token"})
    assert wrong.status_code == 401
    for token in ("tökën", "\ud800"):
        response = client.get("/api/investigations", headers={"X-Ghost-Token": token})
        assert response.status_code == 401
        assert response.get_json()["error"] == "unauthorized"


def test_bearer_and_header_tokens_allow_list(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    header = client.get("/api/investigations", headers=_auth())
    assert header.status_code == 200
    assert header.get_json() == []
    bearer = client.get("/api/investigations", headers={"Authorization": f"Bearer {API_TOKEN}"})
    assert bearer.status_code == 200
    assert bearer.get_json() == []


def test_empty_configured_token_fails_closed(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path, GHOST_API_TOKEN="")
    response = client.get("/api/investigations", headers={"X-Ghost-Token": "anything"})
    assert response.status_code == 401
    assert response.get_json()["error"] == "unauthorized"


def test_options_skips_auth(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    response = client.open(
        "/api/investigations",
        method="OPTIONS",
        headers={"Origin": "http://127.0.0.1:5000", "Access-Control-Request-Method": "GET"},
    )
    assert response.status_code in {200, 204}
    assert response.headers.get("Access-Control-Allow-Origin") == "http://127.0.0.1:5000"


def test_cors_allows_localhost_and_rejects_foreign_origin(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    allowed = client.get(
        "/api/investigations",
        headers={**_auth(), "Origin": "http://localhost:5000"},
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("Access-Control-Allow-Origin") == "http://localhost:5000"
    assert allowed.headers.get("Access-Control-Allow-Origin") != "*"
    assert allowed.headers.get("Access-Control-Allow-Credentials") not in {"true", "True"}

    foreign = client.get(
        "/api/investigations",
        headers={**_auth(), "Origin": "https://evil.example"},
    )
    allow = foreign.headers.get("Access-Control-Allow-Origin")
    assert allow != "*"
    assert allow != "https://evil.example"


def test_rate_limit_applies_after_health(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path, RATE_LIMIT_REQUESTS="1", RATE_LIMIT_PERIOD="60")
    first = client.get("/api/investigations", headers=_auth())
    second = client.get("/api/investigations", headers=_auth())
    assert first.status_code == 200
    assert second.status_code == 429
    assert second.get_json() == {"error": "rate limit exceeded"}


def test_authorized_use_must_be_json_true(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    missing = client.post(
        "/api/investigate",
        headers=_auth(),
        json={"target": "demo_user", "input_type": "username", "modules": ["username"]},
    )
    assert missing.status_code == 400
    assert missing.get_json()["error"] == "authorized_use must be true for API investigations"

    for value in (False, "true", 1):
        response = client.post(
            "/api/investigate",
            headers=_auth(),
            json={
                "target": "demo_user",
                "input_type": "username",
                "modules": ["username"],
                "authorized_use": value,
            },
        )
        assert response.status_code == 400


def test_investigate_requires_a_target(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    response = client.post("/api/investigate", headers=_auth(), json={"authorized_use": True})
    assert response.status_code == 400
    assert "Provide at least one of" in response.get_json()["error"]


def test_email_field_supplies_target_and_input_type(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    started = client.post(
        "/api/investigate",
        headers=_auth(),
        json={"email": "demo_user@example.com", "authorized_use": True, "modules": ["email"]},
    )
    assert started.status_code == 202
    body = started.get_json()
    assert body["target"] == "demo_user@example.com"
    detail = _wait_for_completion(client, body["id"])
    assert detail["input_type"] == "email"
    assert "email" in detail["findings"]


def test_non_list_modules_returns_400(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    response = client.post(
        "/api/investigate",
        headers=_auth(),
        json={
            "target": "demo_user",
            "input_type": "username",
            "modules": "username",
            "authorized_use": True,
        },
    )
    assert response.status_code == 400
    assert "modules" in response.get_json()["error"]


def test_empty_modules_list_uses_default_routing(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    started = client.post(
        "/api/investigate",
        headers=_auth(),
        json={
            "target": "demo_user",
            "input_type": "username",
            "modules": [],
            "authorized_use": True,
        },
    )
    assert started.status_code == 202
    detail = _wait_for_completion(client, started.get_json()["id"])
    assert detail["status"] == "completed"
    assert "username" in detail["findings"]
    assert "social" not in detail["findings"]
    assert "darkweb" not in detail["findings"]


def test_imported_sample_is_readable_over_api(ghost_home, tmp_path):
    runtime = _runtime(ghost_home, tmp_path)
    runtime.store.init()
    payload = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    runtime.store.save_case(payload)
    client = create_app(runtime).test_client()

    listed = client.get("/api/investigations", headers=_auth())
    assert listed.status_code == 200
    rows = listed.get_json()
    assert len(rows) == 1
    assert rows[0]["id"] == SAMPLE_CASE_ID
    assert rows[0]["target"] == "demo_user"
    assert rows[0]["authorized_use"] is True

    detail = client.get(f"/api/investigation/{SAMPLE_CASE_ID}", headers=_auth())
    assert detail.status_code == 200
    body = detail.get_json()
    assert body["scope"] == "authorized self-audit demo"
    assert body["findings"]["username"]["found_count"] == 3
    assert "correlations" not in body
    assert "ai_analysis" not in body

    graph = client.get(f"/api/investigation/{SAMPLE_CASE_ID}/graph", headers=_auth())
    assert graph.status_code == 200
    payload = graph.get_json()
    assert any(node["type"] == "target" and node["label"] == "demo_user" for node in payload["nodes"])

    missing = client.get("/api/investigation/does-not-exist", headers=_auth())
    assert missing.status_code == 404
    missing_graph = client.get("/api/investigation/does-not-exist/graph", headers=_auth())
    assert missing_graph.status_code == 404
    prefix = client.get("/api/investigation/a1b2c3d4", headers=_auth())
    assert prefix.status_code == 404


def test_non_integer_limit_falls_back_to_default(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    response = client.get("/api/investigations?limit=nope", headers=_auth())
    assert response.status_code == 200
    assert response.get_json() == []


def test_background_investigation_persists_under_the_same_id(ghost_home, tmp_path):
    client = _client(ghost_home, tmp_path)
    started = client.post(
        "/api/investigate",
        headers=_auth(),
        json={
            "target": "demo_user",
            "input_type": "username",
            "modules": ["username"],
            "authorized_use": True,
            "scope": "authorized API investigation",
        },
    )
    assert started.status_code == 202
    body = started.get_json()
    assert body["status"] == "running"
    assert body["target"] == "demo_user"
    case_id = body["id"]

    detail = _wait_for_completion(client, case_id)
    assert detail["id"] == case_id
    assert detail["status"] == "completed"
    assert detail["target"] == "demo_user"
    assert detail["authorized_use"] is True
    assert detail["scope"] == "authorized API investigation"
    assert detail["findings"]["username"]["found_count"] == 1
    assert "correlations" not in detail
    assert "ai_analysis" not in detail

    listed = client.get("/api/investigations", headers=_auth())
    assert any(row["id"] == case_id for row in listed.get_json())

    graph = client.get(f"/api/investigation/{case_id}/graph", headers=_auth())
    assert graph.status_code == 200
    graph_body = graph.get_json()
    assert any(node["type"] == "target" for node in graph_body["nodes"])
    assert any(node["type"] == "profile" for node in graph_body["nodes"])


def test_running_map_and_rate_buckets_are_per_app(ghost_home, tmp_path):
    first = _client(ghost_home, tmp_path, RATE_LIMIT_REQUESTS="1", RATE_LIMIT_PERIOD="60")
    second_home = tmp_path / "other-home"
    second_home.mkdir()
    second = _client(second_home, tmp_path, RATE_LIMIT_REQUESTS="1", RATE_LIMIT_PERIOD="60")
    assert first.get("/api/investigations", headers=_auth()).status_code == 200
    assert first.get("/api/investigations", headers=_auth()).status_code == 429
    assert second.get("/api/investigations", headers=_auth()).status_code == 200
    first_state = first.ghost_app.extensions["ghost_api"]
    second_state = second.ghost_app.extensions["ghost_api"]
    assert first_state is not second_state
    assert first_state.rate_hits is not second_state.rate_hits
    assert first_state.running is not second_state.running


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _server_env(home: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "PYTHONPATH": str(REPO_ROOT),
        "GHOST_HOME": str(home),
        "GHOST_HOST": "127.0.0.1",
        "GHOST_DEBUG": "false",
    }
    env.update(extra)
    return env


def test_server_refuses_to_start_without_secret(ghost_home):
    result = subprocess.run(
        [sys.executable, "-m", "ghost1.backend.server"],
        cwd=str(REPO_ROOT),
        env=_server_env(ghost_home, GHOST_PORT=str(_free_port()), GHOST_API_TOKEN=API_TOKEN),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Ghost API refused to start" in combined
    assert "GHOST_SECRET_KEY" in combined


def test_server_refuses_insecure_secret_outside_debug(ghost_home):
    result = subprocess.run(
        [sys.executable, "-m", "ghost1.backend.server"],
        cwd=str(REPO_ROOT),
        env=_server_env(
            ghost_home,
            GHOST_PORT=str(_free_port()),
            GHOST_API_TOKEN=API_TOKEN,
            GHOST_SECRET_KEY="ghost-dev-key",
        ),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "GHOST_SECRET_KEY" in combined


def test_server_refuses_to_start_without_api_token(ghost_home):
    result = subprocess.run(
        [sys.executable, "-m", "ghost1.backend.server"],
        cwd=str(REPO_ROOT),
        env=_server_env(ghost_home, GHOST_PORT=str(_free_port()), GHOST_SECRET_KEY=API_SECRET),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "GHOST_API_TOKEN" in combined


def test_server_debug_still_requires_api_token(ghost_home):
    result = subprocess.run(
        [sys.executable, "-m", "ghost1.backend.server"],
        cwd=str(REPO_ROOT),
        env=_server_env(
            ghost_home,
            GHOST_PORT=str(_free_port()),
            GHOST_DEBUG="true",
        ),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "GHOST_API_TOKEN" in combined


@pytest.fixture
def live_ghost1_server(ghost_home):
    port = _free_port()
    env = _server_env(
        ghost_home,
        GHOST_PORT=str(port),
        GHOST_SECRET_KEY=API_SECRET,
        GHOST_API_TOKEN=API_TOKEN,
        OPENAI_API_KEY="",
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "ghost1.backend.server"],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                output = proc.stdout.read() if proc.stdout else ""
                raise RuntimeError(f"ghost1 API exited before becoming healthy:\n{output}")
            try:
                import urllib.request

                with urllib.request.urlopen(base_url + "/api/health", timeout=0.5) as response:
                    if response.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            proc.terminate()
            raise RuntimeError("ghost1 API did not become healthy")
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_live_ghost1_server_health_and_token_gate(live_ghost1_server):
    import urllib.error
    import urllib.request

    with urllib.request.urlopen(live_ghost1_server + "/api/health", timeout=5) as response:
        assert response.status == 200
        assert json.loads(response.read().decode("utf-8")) == {"status": "ok"}

    denied = urllib.request.Request(live_ghost1_server + "/api/investigations")
    try:
        urllib.request.urlopen(denied, timeout=5)
        raise AssertionError("expected 401")
    except urllib.error.HTTPError as exc:
        assert exc.code == 401
        assert json.loads(exc.read().decode("utf-8"))["error"] == "unauthorized"

    allowed = urllib.request.Request(
        live_ghost1_server + "/api/investigations",
        headers={"X-Ghost-Token": API_TOKEN},
    )
    with urllib.request.urlopen(allowed, timeout=5) as response:
        assert response.status == 200
        assert json.loads(response.read().decode("utf-8")) == []
