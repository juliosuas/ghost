"""Shared helpers for ghost1 storage-slice tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_CASE = REPO_ROOT / "examples" / "sample-username-case.json"
SAMPLE_CASE_ID = "a1b2c3d4-e5f6-4789-8abc-def012345678"
OFFLINE_HOOKS = REPO_ROOT / "tests" / "parity" / "offline"


def run_ghost1(
    args: list[str],
    *,
    home: Path,
    cwd: Path | None = None,
    extra_env: dict[str, str | None] | None = None,
    timeout: int = 30,
    stdin: str | None = None,
    offline: bool = False,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GHOST_HOME"] = str(home)
    env.pop("DATABASE_URL", None)
    existing = env.get("PYTHONPATH", "")
    prefix = str(REPO_ROOT)
    if offline:
        prefix = str(OFFLINE_HOOKS) + os.pathsep + prefix
    env["PYTHONPATH"] = prefix + (os.pathsep + existing if existing else "")
    if extra_env:
        for key, value in extra_env.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
    return subprocess.run(
        [sys.executable, "-m", "ghost1", *args],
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


@pytest.fixture
def ghost_home(tmp_path: Path) -> Path:
    home = tmp_path / "ghost-home"
    home.mkdir()
    return home
