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

from ghost1.collectors import build_registry
from ghost1.collectors.protocol import Collector
from ghost1.config import parse_config
from ghost1.domain import Config, Layout
from ghost1.paths import prepare_storage
from ghost1.report import Reporter
from ghost1.store import Store


@dataclass
class Runtime:
    config: Config
    layout: Layout
    store: Store
    collectors: dict[str, Collector]
    reporter: Reporter
    environ: dict[str, str]


def _merged_environ(environ: Mapping[str, str], *, cwd: Path) -> dict[str, str]:
    """Load cwd ``.env`` without overriding keys already present in ``environ``."""
    merged = {str(key): str(value) for key, value in environ.items()}
    dotenv_path = cwd / ".env"
    if not dotenv_path.is_file():
        return merged
    for key, value in dotenv_values(dotenv_path).items():
        if key in merged or value is None:
            continue
        merged[key] = value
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
