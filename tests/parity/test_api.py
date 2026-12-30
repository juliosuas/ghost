"""Public Flask routes, token checks, and authorized_use policy."""

from __future__ import annotations

import os
import subprocess
import sys
import time

from tests.parity.conftest import API_SECRET, API_TOKEN, REPO_ROOT, SAMPLE_CASE, SAMPLE_CASE_ID, run_cli


def _auth(client):
    return {"X-Ghost-Token": client.api_token}


def test_health_is_public(api_client):
    response = api_client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_case_routes_require_token(api_client):
    assert api_client.get("/api/investigations").status_code == 401
    assert api_client.get("/api/investigations").get_json()["error"] == "unauthorized"
    assert api_client.get(f"/api/investigation/{SAMPLE_CASE_ID}").status_code == 401
    assert api_client.get(f"/api/investigation/{SAMPLE_CASE_ID}/graph").status_code == 401
    denied = api_client.post(
        "/api/investigate",
        json={"target": "demo_user", "input_type": "username", "authorized_use": True},
    )
    assert denied.status_code == 401


def test_wrong_token_is_unauthorized(api_client):
    response = api_client.get("/api/investigations", headers={"X-Ghost-Token": "wrong-token"})
    assert response.status_code == 401
    assert response.get_json()["error"] == "unauthorized"


def test_bearer_and_header_tokens_allow_list(api_client):
    header = api_client.get("/api/investigations", headers=_auth(api_client))
    assert header.status_code == 200
    assert header.get_json() == []
    bearer = api_client.get(
        "/api/investigations",
        headers={"Authorization": f"Bearer {api_client.api_token}"},
    )
    assert bearer.status_code == 200
    assert bearer.get_json() == []


def test_missing_configured_token_fails_closed(tmp_path):
    from ghost.api import create_app
    from ghost.runtime import build_runtime

    home = tmp_path / "empty-token-home"
    runtime = build_runtime(
        {
            "GHOST_HOME": str(home),
            "GHOST_SECRET_KEY": API_SECRET,
            "GHOST_API_TOKEN": "",
            "GHOST_DEBUG": "false",
            "GHOST_HOST": "127.0.0.1",
        },
        cwd=tmp_path,
    )
    client = create_app(runtime).test_client()
    response = client.get("/api/investigations", headers={"X-Ghost-Token": "anything"})
    assert response.status_code == 401


def test_authorized_use_must_be_true(api_client):
    missing = api_client.post(
        "/api/investigate",
        headers=_auth(api_client),
        json={"target": "demo_user", "input_type": "username", "modules": ["username"]},
    )
    assert missing.status_code == 400
    assert missing.get_json()["error"] == "authorized_use must be true for API investigations"

    false = api_client.post(
        "/api/investigate",
        headers=_auth(api_client),
        json={
            "target": "demo_user",
            "input_type": "username",
            "modules": ["username"],
            "authorized_use": False,
        },
    )
    assert false.status_code == 400


def test_investigate_requires_a_target(api_client):
    response = api_client.post(
        "/api/investigate",
        headers=_auth(api_client),
        json={"authorized_use": True},
    )
    assert response.status_code == 400
    assert "Provide at least one of" in response.get_json()["error"]


def test_imported_case_is_readable_over_api(api_client):
    imported = run_cli(["import", str(SAMPLE_CASE)], home=api_client.ghost_home)
    assert imported.returncode == 0, imported.stdout + imported.stderr

    listed = api_client.get("/api/investigations", headers=_auth(api_client))
    assert listed.status_code == 200
    rows = listed.get_json()
    assert len(rows) == 1
    assert rows[0]["id"] == SAMPLE_CASE_ID
    assert rows[0]["target"] == "demo_user"
    assert rows[0]["authorized_use"] is True

    detail = api_client.get(f"/api/investigation/{SAMPLE_CASE_ID}", headers=_auth(api_client))
    assert detail.status_code == 200
    body = detail.get_json()
    assert body["scope"] == "authorized self-audit demo"
    assert body["findings"]["username"]["found_count"] == 3

    graph = api_client.get(f"/api/investigation/{SAMPLE_CASE_ID}/graph", headers=_auth(api_client))
    assert graph.status_code == 200
    payload = graph.get_json()
    assert "nodes" in payload and "links" in payload
    assert any(node["type"] == "target" and node["label"] == "demo_user" for node in payload["nodes"])

    missing = api_client.get("/api/investigation/does-not-exist", headers=_auth(api_client))
    assert missing.status_code == 404
    missing_graph = api_client.get("/api/investigation/does-not-exist/graph", headers=_auth(api_client))
    assert missing_graph.status_code == 404


def test_api_investigate_completes_with_mocked_http(api_client, monkeypatch):
    import aiohttp

    class _Resp:
        status = 404

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def json(self, *args, **kwargs):
            return {}

        async def read(self):
            return b""

        async def text(self):
            return ""

    class _Session:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def get(self, *args, **kwargs):
            return _Resp()

        def post(self, *args, **kwargs):
            return _Resp()

        async def close(self):
            return None

    monkeypatch.setattr(aiohttp, "ClientSession", _Session)

    started = api_client.post(
        "/api/investigate",
        headers=_auth(api_client),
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
    inv_id = body["id"]

    deadline = time.time() + 20
    detail = None
    while time.time() < deadline:
        response = api_client.get(f"/api/investigation/{inv_id}", headers=_auth(api_client))
        assert response.status_code == 200
        detail = response.get_json()
        if detail["status"] != "running":
            break
        time.sleep(0.1)
    assert detail is not None
    assert detail["status"] == "completed"
    assert detail["target"] == "demo_user"
    assert detail["authorized_use"] is True
    assert detail["scope"] == "authorized API investigation"
    assert "username" in detail["findings"]

    graph = api_client.get(f"/api/investigation/{inv_id}/graph", headers=_auth(api_client))
    assert graph.status_code == 200
    assert "nodes" in graph.get_json()


def test_live_server_health_and_token_gate(api_server):
    status, payload, _headers = api_server.request("GET", "/api/health")
    assert status == 200
    assert payload == {"status": "ok"}

    denied, denied_body, _ = api_server.request("GET", "/api/investigations")
    assert denied == 401
    assert denied_body["error"] == "unauthorized"

    allowed, rows, _ = api_server.request("GET", "/api/investigations", token=api_server.token)
    assert allowed == 200
    assert rows == []

    imported = run_cli(["import", str(SAMPLE_CASE)], home=api_server.home)
    assert imported.returncode == 0, imported.stdout + imported.stderr
    detail_status, detail, _ = api_server.request(
        "GET",
        f"/api/investigation/{SAMPLE_CASE_ID}",
        token=api_server.token,
    )
    assert detail_status == 200
    assert detail["target"] == "demo_user"
    graph_status, graph, _ = api_server.request(
        "GET",
        f"/api/investigation/{SAMPLE_CASE_ID}/graph",
        token=api_server.token,
    )
    assert graph_status == 200
    assert graph["nodes"]


def _server_env(home, **extra):
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "GHOST_HOME": str(home),
        "GHOST_HOST": "127.0.0.1",
        "GHOST_DEBUG": "false",
    }
    env.update(extra)
    return env


def test_server_refuses_to_start_without_secret(ghost_home):
    env_result = subprocess.run(
        [sys.executable, "-m", "ghost.backend.server"],
        cwd=str(REPO_ROOT),
        env=_server_env(ghost_home, GHOST_PORT="18767", GHOST_API_TOKEN=API_TOKEN),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    combined = env_result.stdout + env_result.stderr
    assert env_result.returncode != 0
    assert "GHOST_SECRET_KEY" in combined


def test_server_refuses_to_start_without_api_token(ghost_home):
    env_result = subprocess.run(
        [sys.executable, "-m", "ghost.backend.server"],
        cwd=str(REPO_ROOT),
        env=_server_env(ghost_home, GHOST_PORT="18768", GHOST_SECRET_KEY=API_SECRET),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    combined = env_result.stdout + env_result.stderr
    assert env_result.returncode != 0
    assert "GHOST_API_TOKEN" in combined
