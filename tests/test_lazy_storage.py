"""Importing config must not create the Ghost home directory."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_importing_config_does_not_create_home(tmp_path):
    home = tmp_path / "ghost-home"
    env = os.environ.copy()
    env["GHOST_HOME"] = str(home)
    env.pop("DATABASE_URL", None)
    result = subprocess.run(
        [sys.executable, "-c", "import ghost.core.config"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not home.exists()
