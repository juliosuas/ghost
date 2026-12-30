"""Pin current Ghost case-file behavior before the 1.0.0 rewrite.

These tests assert user-visible CLI, SQLite, ingest, and API contracts.
They use synthetic data only. They do not call live sites.

Malformed import currently can raise. Ghost 1.0.0 must reject those files
with a clean error. This file does not pin the crash.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner

from ghost.backend.db import get_investigation, init_db, list_investigations
from ghost.backend import server as server_mod
from ghost.ui.cli import cli

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CASE = REPO_ROOT / "examples" / "sample-username-case.json"
SHERLOCK_CSV = REPO_ROOT / "tests" / "fixtures" / "ingest" / "sherlock-demo_user.csv"
_TEST_API_TOKEN = "test-api-token-not-for-production"


@pytest.fixture(autouse=True)
def _setup_test_db(tmp_path, monkeypatch):
    monkeypatch.setattr("ghost.backend.db.DB_PATH", tmp_path / "ghost.db")
    init_db()
    server_mod.reset_rate_limiter()


def test_cli_import_list_show_export_delete_roundtrip(tmp_path):
    runner = CliRunner()
    imported = runner.invoke(cli, ["import", str(SAMPLE_CASE)])
    assert imported.exit_code == 0, imported.output

    listed = runner.invoke(cli, ["list", "--json"])
    assert listed.exit_code == 0, listed.output
    rows = json.loads(listed.output)
    assert len(rows) == 1
    assert rows[0]["target"] == "demo_user"
    assert rows[0]["authorized_use"] is True
    assert rows[0]["scope"] == "authorized self-audit demo"

    shown = runner.invoke(cli, ["show", "a1b2c3d4", "--json"])
    assert shown.exit_code == 0, shown.output
    case = json.loads(shown.output)
    assert case["id"] == "a1b2c3d4-e5f6-4789-8abc-def012345678"
    assert case["findings"]["username"]["found_count"] == 3

    export_path = tmp_path / "exported-case.json"
    exported = runner.invoke(cli, ["export", "a1b2c3d4", "--output", str(export_path)])
    assert exported.exit_code == 0, exported.output
    exported_case = json.loads(export_path.read_text(encoding="utf-8"))
    assert exported_case["target"] == "demo_user"
    assert exported_case["authorized_use"] is True

    deleted = runner.invoke(cli, ["delete", "a1b2c3d4", "--yes"])
    assert deleted.exit_code == 0, deleted.output
    assert get_investigation(case["id"]) is None


# Frozen schema version 2. Do not derive this SQL or the expected version
# from the current SCHEMA_VERSION constant.
_V2_SCHEMA = """
CREATE TABLE investigations (
    id TEXT PRIMARY KEY,
    target TEXT NOT NULL,
    input_type TEXT NOT NULL,
    scope TEXT DEFAULT '',
    authorized_use INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    started_at TEXT NOT NULL,
    completed_at TEXT,
    summary TEXT DEFAULT '',
    risk_score REAL DEFAULT 0.0,
    errors TEXT DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id TEXT NOT NULL,
    module_name TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    collected_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    value TEXT NOT NULL,
    platform TEXT DEFAULT '',
    confidence REAL DEFAULT 0.0,
    metadata TEXT DEFAULT '{}'
);
CREATE TABLE relationships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id TEXT NOT NULL,
    source_entity_id INTEGER NOT NULL,
    target_entity_id INTEGER NOT NULL,
    relationship_type TEXT NOT NULL,
    evidence TEXT DEFAULT '',
    confidence REAL DEFAULT 0.0
);
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);
INSERT INTO schema_migrations (version) VALUES (2);
"""


def test_schema_v2_database_opens_and_lists_case(tmp_path, monkeypatch):
    db_path = tmp_path / "legacy-v2.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(_V2_SCHEMA)
    conn.execute(
        """
        INSERT INTO investigations
            (id, target, input_type, scope, authorized_use, status, started_at, completed_at, summary, risk_score, errors)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "a1b2c3d4-e5f6-4789-8abc-def012345678",
            "demo_user",
            "username",
            "authorized self-audit demo",
            1,
            "completed",
            "2026-09-17T12:00:00+00:00",
            "2026-09-17T12:00:08+00:00",
            "synthetic sample",
            0.1,
            "[]",
        ),
    )
    conn.execute(
        "INSERT INTO findings (investigation_id, module_name, data) VALUES (?, ?, ?)",
        (
            "a1b2c3d4-e5f6-4789-8abc-def012345678",
            "username",
            json.dumps({"username": "demo_user", "found_count": 3, "profiles": []}),
        ),
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr("ghost.backend.db.DB_PATH", db_path)
    init_db()

    loaded = get_investigation("a1b2c3d4-e5f6-4789-8abc-def012345678")
    assert loaded is not None
    assert loaded["target"] == "demo_user"
    assert loaded["scope"] == "authorized self-audit demo"
    assert loaded["authorized_use"] is True
    assert list_investigations()[0]["id"] == loaded["id"]

    runner = CliRunner()
    shown = runner.invoke(cli, ["show", "a1b2c3d4", "--json"])
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.output)["target"] == "demo_user"


def test_cli_ingest_sherlock_fixture_creates_case():
    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "ingest",
            str(SHERLOCK_CSV),
            "--tool",
            "sherlock",
            "--authorized",
            "--scope",
            "authorized self-audit",
        ],
    )
    assert result.exit_code == 0, result.output
    rows = list_investigations()
    assert len(rows) == 1
    assert rows[0]["target"] == "demo_user"
    stored = get_investigation(rows[0]["id"])
    assert stored is not None
    assert stored["authorized_use"] is True
    assert "ingest" in stored["findings"]


def test_api_investigate_requires_authorized_use(monkeypatch):
    monkeypatch.setattr("ghost.core.config.config.api_token", _TEST_API_TOKEN)
    monkeypatch.setattr(server_mod.config, "api_token", _TEST_API_TOKEN)
    client = server_mod.app.test_client()
    response = client.post(
        "/api/investigate",
        json={"target": "demo_user", "input_type": "username"},
        headers={"Authorization": f"Bearer {_TEST_API_TOKEN}"},
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "authorized_use must be true for API investigations"


def test_api_case_routes_require_token(monkeypatch):
    monkeypatch.setattr("ghost.core.config.config.api_token", _TEST_API_TOKEN)
    monkeypatch.setattr(server_mod.config, "api_token", _TEST_API_TOKEN)
    client = server_mod.app.test_client()
    response = client.get("/api/investigations")
    assert response.status_code == 401
    health = client.get("/api/health")
    assert health.status_code == 200
