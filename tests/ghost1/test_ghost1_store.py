"""SQLite schema, migration, CRUD, and graph extraction."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

from ghost1.runtime import build_runtime
from ghost1.store import SCHEMA_VERSION, Store
from tests.ghost1.conftest import SAMPLE_CASE, SAMPLE_CASE_ID


def _store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "data" / "ghost.db")
    store.init()
    return store


def _sample_payload() -> dict:
    return json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))


def test_fresh_store_lists_empty(tmp_path):
    store = _store(tmp_path)
    assert store.list() == []
    assert (tmp_path / "data" / "ghost.db").is_file()


def test_sample_round_trip_omits_report_only_keys(tmp_path):
    store = _store(tmp_path)
    payload = _sample_payload()
    store.save_case(payload)
    loaded = store.get(SAMPLE_CASE_ID)
    assert loaded is not None
    public = loaded.to_dict()
    assert public["id"] == SAMPLE_CASE_ID
    assert public["target"] == "demo_user"
    assert public["authorized_use"] is True
    assert public["scope"] == "authorized self-audit demo"
    assert public["findings"]["username"]["found_count"] == 3
    assert "correlations" not in public
    assert "ai_analysis" not in public
    assert "provenance" not in public
    graph = store.graph(SAMPLE_CASE_ID)
    assert graph is not None
    assert len(graph.nodes) == 1
    assert graph.nodes[0].type == "target"
    assert graph.links == ()


def test_found_username_profiles_become_graph_links(tmp_path):
    store = _store(tmp_path)
    payload = _sample_payload()
    payload["findings"]["username"]["profiles"][0]["status"] = "found"
    store.save_case(payload)
    graph = store.graph(SAMPLE_CASE_ID)
    assert graph is not None
    assert len(graph.nodes) == 2
    assert len(graph.links) == 1
    assert graph.links[0].type == "has_profile"
    assert graph.links[0].confidence == 0.8


def test_integer_id_is_stored_as_decimal_text(tmp_path):
    store = _store(tmp_path)
    payload = _sample_payload()
    payload["id"] = 12345
    store.save_case(payload)
    loaded = store.get("12345")
    assert loaded is not None
    assert loaded.id == "12345"


def test_delete_cascades_findings_and_entities(tmp_path):
    store = _store(tmp_path)
    store.save_case(_sample_payload())
    assert store.delete(SAMPLE_CASE_ID) is True
    assert store.get(SAMPLE_CASE_ID) is None
    conn = sqlite3.connect(tmp_path / "data" / "ghost.db")
    try:
        assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM relationships").fetchone()[0] == 0
    finally:
        conn.close()


def test_v1_database_migrates_scope_columns(tmp_path):
    db_path = tmp_path / "v1.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE investigations (
            id TEXT PRIMARY KEY,
            target TEXT NOT NULL,
            input_type TEXT NOT NULL,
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
        INSERT INTO investigations (id, target, input_type, status, started_at, completed_at, summary)
        VALUES ('legacy-case', 'demo_user', 'username', 'completed', '2026-01-01T00:00:00+00:00',
                '2026-01-01T00:00:01+00:00', 'legacy');
        """
    )
    conn.commit()
    conn.close()

    store = Store(db_path)
    store.init()
    loaded = store.get("legacy-case")
    assert loaded is not None
    assert loaded.scope == ""
    assert loaded.authorized_use is False
    listed = store.list()
    assert listed[0].id == "legacy-case"

    conn = sqlite3.connect(db_path)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(investigations)")}
        versions = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    finally:
        conn.close()
    assert "scope" in columns
    assert "authorized_use" in columns
    assert SCHEMA_VERSION in versions


def test_attach_ingest_appends_records_and_keeps_other_findings(tmp_path):
    store = _store(tmp_path)
    payload = _sample_payload()
    payload["findings"]["ingest"] = {
        "records": [
            {
                "source_format": "csv",
                "platform": "Example",
                "subject": "demo_user",
                "status": "Claimed",
                "url": "https://example.com/demo_user",
                "fields": {"url_user": "https://example.com/demo_user"},
                "tool": "sherlock",
                "source_name": "first.csv",
                "provenance": {
                    "tool": "sherlock",
                    "tool_version": None,
                    "ingested_at": "2026-10-09T08:33:00+00:00",
                    "source_sha256": "abc",
                    "url": "https://example.com/demo_user",
                },
            }
        ]
    }
    store.save_case(payload)
    store.attach_ingest(
        SAMPLE_CASE_ID,
        payload["findings"]["ingest"]["records"]
        + [
            {
                "source_format": "simple",
                "platform": "Other",
                "subject": "demo_user",
                "status": "Claimed",
                "url": "https://example.org/demo_user",
                "fields": {"url_user": "https://example.org/demo_user"},
                "tool": "maigret",
                "source_name": "second.json",
                "provenance": {
                    "tool": "maigret",
                    "tool_version": None,
                    "ingested_at": "2026-10-09T08:34:00+00:00",
                    "source_sha256": "def",
                    "url": "https://example.org/demo_user",
                },
            }
        ],
        completed_at="2026-10-09T08:34:00+00:00",
        mark_authorized=True,
    )
    loaded = store.get(SAMPLE_CASE_ID)
    assert loaded is not None
    assert loaded.summary == payload["summary"]
    assert loaded.findings["username"]["found_count"] == 3
    assert len(loaded.findings["ingest"]["records"]) == 2
    assert loaded.authorized_use is True
    assert loaded.completed_at == "2026-10-09T08:34:00+00:00"
    graph = store.graph(SAMPLE_CASE_ID)
    assert graph is not None
    profile_values = {node.label for node in graph.nodes if node.type == "profile"}
    assert profile_values == {"https://example.com/demo_user", "https://example.org/demo_user"}


def test_attach_ingest_missing_case_raises(tmp_path):
    store = _store(tmp_path)
    try:
        store.attach_ingest("missing", [], completed_at="2026-10-09T08:33:00+00:00")
    except LookupError:
        return
    raise AssertionError("attach_ingest should fail for a missing case")


def test_copied_v2_database_with_wal_loads_in_another_home(tmp_path):
    source_home = tmp_path / "source"
    runtime = build_runtime({"GHOST_HOME": str(source_home)})
    runtime.store.init()
    runtime.store.save_case(_sample_payload())

    source_db = source_home / "data" / "ghost.db"
    new_home = tmp_path / "copied"
    (new_home / "data").mkdir(parents=True)
    shutil.copy2(source_db, new_home / "data" / "ghost.db")
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(source_db) + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, Path(str(new_home / "data" / "ghost.db") + suffix))

    copied = build_runtime({"GHOST_HOME": str(new_home)})
    copied.store.init()
    listed = copied.store.list()
    assert len(listed) == 1
    assert listed[0].id == SAMPLE_CASE_ID
    shown = copied.store.get(SAMPLE_CASE_ID)
    assert shown is not None
    assert shown.target == "demo_user"
