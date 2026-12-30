"""Shared drivers for black-box Ghost parity tests."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_CASE = REPO_ROOT / "examples" / "sample-username-case.json"
INGEST_FIXTURES = REPO_ROOT / "tests" / "fixtures" / "ingest"
OFFLINE_HOOKS = Path(__file__).resolve().parent / "offline"
SAMPLE_CASE_ID = "a1b2c3d4-e5f6-4789-8abc-def012345678"

API_TOKEN = "parity-test-api-token"
API_SECRET = "parity-test-secret-not-a-default"

REPORT_PROVENANCE_KEYS = frozenset(
    {
        "generated_at",
        "target",
        "input_type",
        "investigation_id",
        "scope",
        "authorized_use",
        "modules_run",
        "module_count",
        "source_urls",
        "source_url_count",
        "module_errors",
        "global_errors",
    }
)
INGEST_PROVENANCE_KEYS = frozenset({"tool", "tool_version", "ingested_at", "source_sha256", "url"})


def _base_env(home: Path, *, offline: bool = False) -> dict[str, str]:
    env = os.environ.copy()
    env["GHOST_HOME"] = str(home)
    env.pop("DATABASE_URL", None)
    env.pop("OPENAI_API_KEY", None)
    if offline:
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(OFFLINE_HOOKS) + (os.pathsep + existing if existing else "")
    return env


def run_cli(
    args: list[str],
    *,
    home: Path,
    cwd: Path | None = None,
    extra_env: dict[str, str | None] | None = None,
    offline: bool = False,
    timeout: int = 60,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    env = _base_env(home, offline=offline)
    if extra_env:
        for key, value in extra_env.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
    return subprocess.run(
        [sys.executable, "-m", "ghost", *args],
        cwd=str(cwd or REPO_ROOT),
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def load_json_output(result: subprocess.CompletedProcess[str]) -> object:
    return json.loads(result.stdout)


def user_data_marker() -> tuple[Path, float | None, int | None]:
    """Return the platform default Ghost database path and its identity."""
    from platformdirs import user_data_dir

    db_path = Path(user_data_dir("ghost")) / "data" / "ghost.db"
    if not db_path.exists():
        return db_path, None, None
    stat = db_path.stat()
    return db_path, stat.st_mtime, stat.st_size


@pytest.fixture
def ghost_home(tmp_path: Path) -> Path:
    home = tmp_path / "ghost-home"
    home.mkdir()
    return home


@pytest.fixture
def cli(ghost_home: Path):
    def _cli(args: list[str], **kwargs):
        return run_cli(args, home=ghost_home, **kwargs)

    return _cli


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class ApiServer:
    def __init__(self, base_url: str, token: str, home: Path):
        self.base_url = base_url
        self.token = token
        self.home = home

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        headers: dict[str, str] | None = None,
        body: dict | None = None,
        timeout: float = 10,
    ) -> tuple[int, object, dict[str, str]]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req_headers = {"Accept": "application/json"}
        if token:
            req_headers["X-Ghost-Token"] = token
        if body is not None:
            req_headers["Content-Type"] = "application/json"
        if headers:
            req_headers.update(headers)
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers=req_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                payload: object
                if response.headers.get_content_type() == "application/json":
                    payload = json.loads(raw.decode("utf-8") or "null")
                else:
                    payload = raw.decode("utf-8")
                return response.status, payload, dict(response.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            content_type = exc.headers.get_content_type() if exc.headers else ""
            if content_type == "application/json":
                payload = json.loads(raw.decode("utf-8") or "null")
            else:
                payload = raw.decode("utf-8")
            return exc.code, payload, dict(exc.headers or {})


@pytest.fixture
def api_server(ghost_home: Path) -> Iterator[ApiServer]:
    port = _free_port()
    env = _base_env(ghost_home, offline=True)
    env.update(
        {
            "GHOST_SECRET_KEY": API_SECRET,
            "GHOST_API_TOKEN": API_TOKEN,
            "GHOST_HOST": "127.0.0.1",
            "GHOST_PORT": str(port),
            "GHOST_DEBUG": "false",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "ghost.backend.server"],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    last_error = "server did not start"
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                output = proc.stdout.read() if proc.stdout else ""
                raise RuntimeError(f"Ghost API exited before becoming healthy:\n{output}")
            try:
                with urllib.request.urlopen(base_url + "/api/health", timeout=0.5) as response:
                    if response.status == 200:
                        break
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                last_error = str(exc)
                time.sleep(0.1)
        else:
            proc.terminate()
            raise RuntimeError(f"Ghost API did not become healthy: {last_error}")
        yield ApiServer(base_url, API_TOKEN, ghost_home)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


@pytest.fixture
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Flask test client pointed at a throwaway SQLite file."""
    home = tmp_path / "flask-home"
    home.mkdir()
    monkeypatch.setenv("GHOST_HOME", str(home))
    monkeypatch.setenv("GHOST_SECRET_KEY", API_SECRET)
    monkeypatch.setenv("GHOST_API_TOKEN", API_TOKEN)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from ghost.api import create_app
    from ghost.runtime import build_runtime

    runtime = build_runtime(
        {
            "GHOST_HOME": str(home),
            "GHOST_SECRET_KEY": API_SECRET,
            "GHOST_API_TOKEN": API_TOKEN,
            "GHOST_DEBUG": "false",
            "GHOST_HOST": "127.0.0.1",
            "GHOST_PORT": "5000",
        },
        cwd=tmp_path,
    )
    app = create_app(runtime)
    client = app.test_client()
    client.ghost_home = home  # type: ignore[attr-defined]
    client.api_token = API_TOKEN  # type: ignore[attr-defined]
    client.ghost_runtime = runtime  # type: ignore[attr-defined]
    return client
