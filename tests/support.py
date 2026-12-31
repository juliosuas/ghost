"""Shared helpers for rewritten historical tests."""

from __future__ import annotations

from pathlib import Path

from ghost.runtime import Runtime, build_runtime
from ghost.store import Store


def isolate_home(tmp_path: Path, monkeypatch, name: str = "home") -> Path:
    home = tmp_path / name
    monkeypatch.setenv("GHOST_HOME", str(home))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return home


def runtime_for(home: Path) -> Runtime:
    runtime = build_runtime({"GHOST_HOME": str(home)})
    runtime.store.init()
    return runtime


def store_for(home: Path) -> Store:
    return runtime_for(home).store


def case_payload(**overrides) -> dict:
    payload = {
        "id": "case-0001",
        "target": "demo_user",
        "input_type": "username",
        "scope": "authorized self-audit demo",
        "authorized_use": True,
        "status": "completed",
        "started_at": "2026-01-01T00:00:00+00:00",
        "completed_at": "2026-01-01T00:00:01+00:00",
        "summary": "",
        "risk_score": 0.0,
        "errors": [],
        "findings": {},
    }
    payload.update(overrides)
    return payload
