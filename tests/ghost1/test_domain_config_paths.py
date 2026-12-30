"""Domain helpers, config parsing, and private path layout."""

from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path

import pytest

from ghost.config import ConfigError, parse_config
from ghost.domain import detect_input_type, is_safe_case_id
from ghost.paths import (
    migrate_legacy_database,
    mode_bits,
    prepare_storage,
    resolve_layout,
)
from ghost.runtime import build_runtime


UNSAFE_IDS = ["../../escaped", "..", ".", "", "a/b", "a\\b", "/abs", "a\x00b"]


def test_importing_ghost_modules_does_not_prepare_storage(tmp_path, monkeypatch):
    home = tmp_path / "should-not-exist"
    monkeypatch.setenv("GHOST_HOME", str(home))
    import ghost
    import ghost.cli
    import ghost.config
    import ghost.paths
    import ghost.runtime
    import ghost.store

    assert ghost.__version__ == "1.0.0"
    assert not home.exists()
    assert ghost.cli is not None
    assert ghost.config is not None
    assert ghost.paths is not None
    assert ghost.runtime is not None
    assert ghost.store is not None


def test_safe_and_unsafe_case_ids():
    assert is_safe_case_id("a1b2c3d4-e5f6-4789-8abc-def012345678")
    assert is_safe_case_id(12345)
    for bad in UNSAFE_IDS + [None, True, False, ["x"], 1.5]:
        assert not is_safe_case_id(bad), bad


def test_detect_input_type_ordered_rules():
    assert detect_input_type("demo_user@example.com") == "email"
    assert detect_input_type("+15555550100") == "phone"
    assert detect_input_type("example.com") == "domain"
    assert detect_input_type("Jane Doe") == "name"
    assert detect_input_type("demo_user") == "username"


def test_parse_config_defaults_and_blank_overrides():
    config = parse_config({"GHOST_HOME": "  ", "DATABASE_URL": "\t", "GHOST_DEBUG": "TRUE"})
    assert config.host == "127.0.0.1"
    assert config.port == 5000
    assert config.debug is True
    assert config.secret_key == ""
    assert config.database_url == ""
    assert config.openai_model == "gpt-4o"
    assert "social" not in config.enabled_modules
    assert config.experimental_modules == frozenset({"social", "darkweb"})


def test_parse_config_rejects_non_integer_port():
    with pytest.raises(ConfigError, match="GHOST_PORT must be an integer"):
        parse_config({"GHOST_PORT": "nope"})


def test_path_precedence(tmp_path, monkeypatch):
    monkeypatch.setattr("ghost.paths.user_data_dir", lambda app: str(tmp_path / "xdg"))
    platform = resolve_layout({})
    assert platform.source == "platformdirs"
    assert platform.database_path == tmp_path / "xdg" / "data" / "ghost.db"

    home = tmp_path / "custom"
    ghost_home = resolve_layout({"GHOST_HOME": str(home)})
    assert ghost_home.source == "GHOST_HOME"
    assert ghost_home.home == home
    assert ghost_home.investigations_dir == home / "investigations"

    database = tmp_path / "explicit" / "case.db"
    overridden = resolve_layout({"DATABASE_URL": f"sqlite:///{database}", "GHOST_HOME": str(home)})
    assert overridden.source == "DATABASE_URL"
    assert overridden.database_path == database
    assert overridden.home == home

    relative = resolve_layout({"DATABASE_URL": "sqlite:///ghost.db", "GHOST_HOME": str(home)})
    assert relative.database_path == home / "data" / "ghost.db"

    memory = resolve_layout({"DATABASE_URL": ":memory:", "GHOST_HOME": str(home)})
    assert str(memory.database_path) == ":memory:"


def test_unsupported_database_url_raises_config_error(tmp_path):
    with pytest.raises(ConfigError, match="Unsupported DATABASE_URL scheme 'postgresql'"):
        resolve_layout({"DATABASE_URL": "postgresql://localhost/ghost", "GHOST_HOME": str(tmp_path)})


def test_prepare_storage_sets_private_modes(tmp_path):
    previous = os.umask(0)
    home = tmp_path / "private"
    try:
        layout = prepare_storage({"GHOST_HOME": str(home)})
        runtime = build_runtime({"GHOST_HOME": str(home)})
        runtime.store.init()
    finally:
        os.umask(previous)

    assert mode_bits(layout.home) == 0o700
    assert mode_bits(layout.data_dir) == 0o700
    assert mode_bits(layout.investigations_dir) == 0o700
    assert mode_bits(layout.database_path) == 0o600
    assert stat.S_IMODE(layout.home.stat().st_mode) & 0o077 == 0


def test_existing_home_is_tightened(tmp_path):
    home = tmp_path / "loose"
    home.mkdir(mode=0o755)
    layout = prepare_storage({"GHOST_HOME": str(home)})
    assert mode_bits(layout.home) == 0o700


def _write_legacy(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE marker (value TEXT)")
    conn.execute("INSERT INTO marker (value) VALUES (?)", (value,))
    conn.commit()
    conn.close()
    os.chmod(path, 0o644)


def test_legacy_database_is_copied_not_moved(tmp_path):
    legacy = tmp_path / "package" / "data" / "ghost.db"
    _write_legacy(legacy, "legacy-sqlite")
    home = tmp_path / "home"
    layout = prepare_storage({"GHOST_HOME": str(home)}, legacy_path=legacy)
    conn = sqlite3.connect(layout.database_path)
    try:
        assert conn.execute("SELECT value FROM marker").fetchone()[0] == "legacy-sqlite"
    finally:
        conn.close()
    assert legacy.is_file()
    assert mode_bits(legacy) == 0o644
    assert mode_bits(layout.database_path) == 0o600
    assert legacy.stat().st_ino != layout.database_path.stat().st_ino


def test_legacy_copy_skipped_when_database_url_set(tmp_path):
    legacy = tmp_path / "package" / "data" / "ghost.db"
    _write_legacy(legacy, "legacy-sqlite")
    dest = tmp_path / "explicit.db"
    copied = migrate_legacy_database(dest, database_url="sqlite:///somewhere.db", legacy_path=legacy)
    assert copied is False
    assert not dest.exists()
    assert legacy.exists()


def test_build_runtime_loads_cwd_dotenv_without_override(tmp_path, monkeypatch):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / ".env").write_text("GHOST_HOME=from-dotenv\nOPENAI_MODEL=from-file\n", encoding="utf-8")
    isolated_package = tmp_path / "isolated-package"
    isolated_package.mkdir()
    monkeypatch.setattr("ghost.runtime._config_module_dir", lambda: isolated_package)
    home = tmp_path / "explicit-home"
    runtime = build_runtime({"GHOST_HOME": str(home)}, cwd=cwd)
    assert runtime.layout.home == home
    runtime_from_file = build_runtime({}, cwd=cwd)
    assert runtime_from_file.config.openai_model == "from-file"
    assert runtime_from_file.layout.home == (cwd / "from-dotenv").resolve()


def test_dotenv_search_finds_repo_root_when_cwd_is_elsewhere(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    package = repo / "ghost"
    package.mkdir(parents=True)
    (package / "config.py").write_text("# installed config module\n", encoding="utf-8")
    (repo / ".env").write_text("OPENAI_MODEL=from-repo-root\nGHOST_HOME=from-repo-root\n", encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    home = tmp_path / "explicit-home"
    monkeypatch.setattr("ghost.runtime._config_module_dir", lambda: package)

    runtime = build_runtime({"GHOST_HOME": str(home)}, cwd=elsewhere)
    assert runtime.config.openai_model == "from-repo-root"
    assert runtime.layout.home == home

    from_file = build_runtime({}, cwd=elsewhere)
    assert from_file.config.openai_model == "from-repo-root"
    assert from_file.layout.home == (elsewhere / "from-repo-root").resolve()
