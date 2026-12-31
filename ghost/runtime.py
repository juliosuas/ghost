"""Composition root for Ghost 1.0.

``build_runtime`` is the only place that turns an environ mapping into Config,
Layout, Store, collectors, and the reporter. Importing this module does not
prepare storage.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from ghost.collectors import build_registry
from ghost.collectors.protocol import Collector
from ghost.config import parse_config
from ghost.domain import Config, Layout
from ghost.paths import prepare_storage
from ghost.report import Reporter
from ghost.store import Store


def _config_module_dir() -> Path:
    """Directory of the installed ``ghost.config`` module."""
    from ghost import config as config_module

    return Path(config_module.__file__).resolve().parent


def _find_dotenv_upward(start: Path) -> Path | None:
    """Walk ``start`` and its parents for a ``.env`` file, matching python-dotenv."""
    directory = start.resolve()
    for candidate_dir in (directory, *directory.parents):
        candidate = candidate_dir / ".env"
        if candidate.is_file():
            return candidate
    return None


def _apply_dotenv(merged: dict[str, str], path: Path) -> None:
    """Copy dotenv keys that are not already present in ``merged``."""
    for key, value in dotenv_values(path).items():
        if key in merged or value is None:
            continue
        merged[key] = value


@dataclass
class Runtime:
    config: Config
    layout: Layout
    store: Store
    collectors: dict[str, Collector]
    reporter: Reporter
    environ: dict[str, str]


def _merged_environ(environ: Mapping[str, str], *, cwd: Path) -> dict[str, str]:
    """Load ``.env`` files without overriding keys already present in ``environ``.

    Search walks upward from the installed config module, so a source checkout
    finds the repo-root ``.env`` even when the process cwd is elsewhere. A cwd
    ``.env`` is loaded afterwards for keys that are still unset.
    """
    merged = {str(key): str(value) for key, value in environ.items()}
    loaded: set[Path] = set()
    config_env = _find_dotenv_upward(_config_module_dir())
    if config_env is not None:
        _apply_dotenv(merged, config_env)
        loaded.add(config_env.resolve())
    cwd_env = cwd / ".env"
    if cwd_env.is_file() and cwd_env.resolve() not in loaded:
        _apply_dotenv(merged, cwd_env)
    return merged


def build_runtime(environ: Mapping[str, str], *, cwd: Path | str | None = None) -> Runtime:
    """Parse config, prepare private paths, and open the SQLite store."""
    working_dir = Path.cwd() if cwd is None else Path(cwd)
    merged = _merged_environ(environ, cwd=working_dir)
    config = parse_config(merged)
    layout = prepare_storage(merged, cwd=working_dir)
    store = Store(layout.database_path)
    collectors = build_registry(config)
    reporter = Reporter(layout)
    return Runtime(
        config=config,
        layout=layout,
        store=store,
        collectors=collectors,
        reporter=reporter,
        environ=merged,
    )
