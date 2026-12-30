"""SQLite case store for Ghost 1.0.

The store owns one database path. Connections enable WAL, foreign keys, and a
busy timeout. Schema version 2 is recorded in schema_migrations. A v1 database
that lacks scope and authorized_use is migrated on init.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ghost1.domain import Case, CaseSummary, Entity, Graph, GraphLink, GraphNode, Relationship
from ghost1.paths import DIR_MODE, restrict_db_file

SCHEMA_VERSION = 2

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS investigations (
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

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    value TEXT NOT NULL,
    platform TEXT DEFAULT '',
    confidence REAL DEFAULT 0.0,
    metadata TEXT DEFAULT '{}',
    FOREIGN KEY (investigation_id) REFERENCES investigations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id TEXT NOT NULL,
    module_name TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    collected_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (investigation_id) REFERENCES investigations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS relationships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id TEXT NOT NULL,
    source_entity_id INTEGER NOT NULL,
    target_entity_id INTEGER NOT NULL,
    relationship_type TEXT NOT NULL,
    evidence TEXT DEFAULT '',
    confidence REAL DEFAULT 0.0,
    FOREIGN KEY (investigation_id) REFERENCES investigations(id) ON DELETE CASCADE,
    FOREIGN KEY (source_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY (target_entity_id) REFERENCES entities(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_investigations_target ON investigations(target);
CREATE INDEX IF NOT EXISTS idx_investigations_status ON investigations(status);
CREATE INDEX IF NOT EXISTS idx_investigations_created_at ON investigations(created_at);
CREATE INDEX IF NOT EXISTS idx_entities_investigation ON entities(investigation_id);
CREATE INDEX IF NOT EXISTS idx_entities_type_value ON entities(entity_type, value);
CREATE INDEX IF NOT EXISTS idx_findings_investigation ON findings(investigation_id);
CREATE INDEX IF NOT EXISTS idx_relationships_investigation ON relationships(investigation_id);
"""


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _json_load(raw: object, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if not isinstance(raw, str):
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


class Store:
    """SQLite-backed case file store."""

    def __init__(self, database_path: Path | str):
        self.database_path = Path(database_path) if str(database_path) != ":memory:" else Path(":memory:")

    def connect(self) -> sqlite3.Connection:
        path = self.database_path
        if str(path) != ":memory:":
            parent_existed = path.parent.exists()
            path.parent.mkdir(parents=True, exist_ok=True)
            if not parent_existed:
                try:
                    path.parent.chmod(DIR_MODE)
                except OSError:
                    pass
            restrict_db_file(path)
        conn = sqlite3.connect(str(path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        if str(path) != ":memory:":
            restrict_db_file(path)
        return conn

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
            restrict_db_file(self.database_path)

    def init(self) -> None:
        """Create schema v2 and migrate a v1 investigations table when needed."""
        with self._db() as conn:
            conn.executescript(_SCHEMA_SQL)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(investigations)").fetchall()}
            if "scope" not in columns:
                conn.execute("ALTER TABLE investigations ADD COLUMN scope TEXT DEFAULT ''")
            if "authorized_use" not in columns:
                conn.execute("ALTER TABLE investigations ADD COLUMN authorized_use INTEGER NOT NULL DEFAULT 0")
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)",
                (SCHEMA_VERSION,),
            )

    def save_case(self, payload: Mapping[str, Any]) -> None:
        """Insert or replace a case, its findings, and extracted graph rows."""
        case_id = str(payload["id"])
        findings = payload.get("findings", {})
        if not isinstance(findings, dict):
            findings = {}
        errors = payload.get("errors", [])
        if not isinstance(errors, list):
            errors = [str(errors)]
        with self._db() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO investigations
                    (id, target, input_type, scope, authorized_use, status, started_at,
                     completed_at, summary, risk_score, errors)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    case_id,
                    payload["target"],
                    payload["input_type"],
                    payload.get("scope", "") or "",
                    1 if payload.get("authorized_use", False) else 0,
                    payload["status"],
                    payload["started_at"],
                    payload.get("completed_at"),
                    payload.get("summary", "") or "",
                    float(payload.get("risk_score") or 0.0),
                    json.dumps(errors),
                ),
            )
            conn.execute("DELETE FROM findings WHERE investigation_id = ?", (case_id,))
            for module_name, data in findings.items():
                conn.execute(
                    "INSERT INTO findings (investigation_id, module_name, data) VALUES (?, ?, ?)",
                    (case_id, str(module_name), json.dumps(data, default=str)),
                )
            self._store_entities_and_relationships(conn, case_id, payload, findings)

    def _store_entities_and_relationships(
        self,
        conn: sqlite3.Connection,
        investigation_id: str,
        payload: Mapping[str, Any],
        findings: Mapping[str, Any],
    ) -> None:
        conn.execute("DELETE FROM entities WHERE investigation_id = ?", (investigation_id,))
        conn.execute("DELETE FROM relationships WHERE investigation_id = ?", (investigation_id,))

        entity_map: dict[tuple[str, str], int] = {}

        def ensure_entity(
            etype: str,
            value: str,
            platform: str = "",
            confidence: float = 0.5,
            metadata: dict[str, Any] | None = None,
        ) -> int:
            key = (etype, value)
            if key in entity_map:
                return entity_map[key]
            cur = conn.execute(
                """
                INSERT INTO entities
                    (investigation_id, entity_type, value, platform, confidence, metadata)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (investigation_id, etype, value, platform, confidence, json.dumps(metadata or {})),
            )
            eid = int(cur.lastrowid)
            entity_map[key] = eid
            return eid

        def add_relationship(
            source: int,
            target: int,
            rel_type: str,
            confidence: float,
            evidence: str = "",
        ) -> None:
            conn.execute(
                """
                INSERT INTO relationships
                    (investigation_id, source_entity_id, target_entity_id,
                     relationship_type, evidence, confidence)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (investigation_id, source, target, rel_type, evidence, confidence),
            )

        target_value = str(payload["target"])
        target_eid = ensure_entity("target", target_value, confidence=1.0)

        username_finding = _as_dict(findings.get("username"))
        for profile in _as_list(username_finding.get("profiles")):
            if not isinstance(profile, dict) or profile.get("status") != "found":
                continue
            eid = ensure_entity("profile", str(profile.get("url", "")), platform=str(profile.get("platform", "")))
            add_relationship(target_eid, eid, "has_profile", 0.8)

        social_finding = _as_dict(findings.get("social"))
        for profile in _as_list(social_finding.get("profiles")):
            if not isinstance(profile, dict):
                continue
            platform = str(profile.get("platform", ""))
            value = str(profile.get("url", profile.get("username", "")))
            eid = ensure_entity("profile", value, platform=platform)
            add_relationship(target_eid, eid, "has_profile", 0.9)

        self._insert_ingest_entities(conn, investigation_id, target_eid, findings.get("ingest"))

        email_data = _as_dict(findings.get("email"))
        if email_data.get("email"):
            email_value = str(email_data["email"])
            eid = ensure_entity("email", email_value)
            add_relationship(target_eid, eid, "has_email", 0.9)

        breaches = _as_dict(email_data.get("breaches"))
        for breach in _as_list(breaches.get("breaches")):
            if not isinstance(breach, dict):
                continue
            eid = ensure_entity("breach", str(breach.get("name", "")), metadata=breach)
            email_key = ("email", str(email_data.get("email", target_value)))
            src = entity_map.get(email_key, target_eid)
            add_relationship(src, eid, "breached_in", 0.95, evidence=str(breach.get("date", "")))

        correlations = _as_dict(payload.get("correlations"))
        for identity in _as_list(correlations.get("identities")):
            if not isinstance(identity, dict):
                continue
            ensure_entity(
                str(identity.get("type", "identity")),
                str(identity.get("value", "")),
                confidence=float(identity.get("confidence", 0.5) or 0.5),
            )
        for loc in _as_list(correlations.get("locations")):
            if not isinstance(loc, dict):
                continue
            metadata = {key: loc[key] for key in ("lat", "lon", "source") if key in loc}
            ensure_entity("location", str(loc.get("value", "")), metadata=metadata)

    def _insert_ingest_entities(
        self,
        conn: sqlite3.Connection,
        investigation_id: str,
        target_eid: int,
        ingest_findings: object,
    ) -> None:
        if not isinstance(ingest_findings, dict):
            return
        seen: set[tuple[str, str]] = set()
        for record in _as_list(ingest_findings.get("records")):
            if not isinstance(record, dict) or record.get("status") != "Claimed":
                continue
            platform = record.get("platform") or ""
            if not isinstance(platform, str):
                platform = str(platform)
            provenance = record.get("provenance") if isinstance(record.get("provenance"), dict) else {}
            metadata = {"ingest_tool": record.get("tool") or "", "provenance": provenance}
            url = record.get("url")
            if isinstance(url, str) and url:
                key = ("profile", url)
                if key in seen:
                    continue
                seen.add(key)
                eid = conn.execute(
                    """
                    INSERT INTO entities
                        (investigation_id, entity_type, value, platform, confidence, metadata)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (investigation_id, "profile", url, platform, 0.6, json.dumps(metadata)),
                ).lastrowid
                conn.execute(
                    """
                    INSERT INTO relationships
                        (investigation_id, source_entity_id, target_entity_id, relationship_type, confidence)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (investigation_id, target_eid, eid, "has_profile", 0.6),
                )
                continue

            fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
            domain = fields.get("domain") or ""
            if isinstance(domain, str) and domain:
                key = ("account", domain)
                if key in seen:
                    continue
                seen.add(key)
                eid = conn.execute(
                    """
                    INSERT INTO entities
                        (investigation_id, entity_type, value, platform, confidence, metadata)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (investigation_id, "account", domain, platform, 0.6, json.dumps(metadata)),
                ).lastrowid
                conn.execute(
                    """
                    INSERT INTO relationships
                        (investigation_id, source_entity_id, target_entity_id, relationship_type, confidence)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (investigation_id, target_eid, eid, "has_account", 0.6),
                )

    def get(self, investigation_id: str) -> Case | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM investigations WHERE id = ?", (investigation_id,)).fetchone()
            if row is None:
                return None
            return self._case_from_row(conn, row)

    def list(self, limit: int = 50, offset: int = 0) -> list[CaseSummary]:
        with self._db() as conn:
            rows = conn.execute(
                """
                SELECT
                    id, target, input_type, scope, authorized_use, status,
                    started_at, completed_at, risk_score, summary
                FROM investigations
                ORDER BY started_at DESC
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
            return [self._summary_from_row(row) for row in rows]

    def graph(self, investigation_id: str) -> Graph | None:
        with self._db() as conn:
            row = conn.execute("SELECT id FROM investigations WHERE id = ?", (investigation_id,)).fetchone()
            if row is None:
                return None
            entities = conn.execute(
                """
                SELECT id, entity_type, value, platform, confidence
                FROM entities WHERE investigation_id = ?
                """,
                (investigation_id,),
            ).fetchall()
            relationships = conn.execute(
                """
                SELECT source_entity_id, target_entity_id, relationship_type, confidence
                FROM relationships WHERE investigation_id = ?
                """,
                (investigation_id,),
            ).fetchall()
            nodes = tuple(
                GraphNode(
                    id=int(entity["id"]),
                    label=str(entity["value"])[:60],
                    type=str(entity["entity_type"]),
                    platform=str(entity["platform"] or ""),
                    confidence=float(entity["confidence"] or 0.0),
                )
                for entity in entities
            )
            entity_ids = {node.id for node in nodes}
            links = tuple(
                GraphLink(
                    source=int(rel["source_entity_id"]),
                    target=int(rel["target_entity_id"]),
                    type=str(rel["relationship_type"]),
                    confidence=float(rel["confidence"] or 0.0),
                )
                for rel in relationships
                if rel["source_entity_id"] in entity_ids and rel["target_entity_id"] in entity_ids
            )
            return Graph(nodes=nodes, links=links)

    def delete(self, investigation_id: str) -> bool:
        with self._db() as conn:
            cur = conn.execute("DELETE FROM investigations WHERE id = ?", (investigation_id,))
            return cur.rowcount > 0

    def _summary_from_row(self, row: sqlite3.Row) -> CaseSummary:
        return CaseSummary(
            id=str(row["id"]),
            target=str(row["target"]),
            input_type=str(row["input_type"]),
            scope=str(row["scope"] or ""),
            authorized_use=bool(row["authorized_use"]),
            status=str(row["status"]),
            started_at=str(row["started_at"]),
            completed_at=row["completed_at"],
            risk_score=float(row["risk_score"] or 0.0),
            summary=str(row["summary"] or ""),
        )

    def _case_from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Case:
        investigation_id = str(row["id"])
        findings_rows = conn.execute(
            "SELECT module_name, data FROM findings WHERE investigation_id = ?",
            (investigation_id,),
        ).fetchall()
        findings = {str(item["module_name"]): _json_load(item["data"], {}) for item in findings_rows}

        entities = []
        for entity in conn.execute(
            "SELECT * FROM entities WHERE investigation_id = ?",
            (investigation_id,),
        ).fetchall():
            metadata = _json_load(entity["metadata"], {})
            if not isinstance(metadata, dict):
                metadata = {}
            entities.append(
                Entity(
                    id=int(entity["id"]),
                    investigation_id=str(entity["investigation_id"]),
                    entity_type=str(entity["entity_type"]),
                    value=str(entity["value"]),
                    platform=str(entity["platform"] or ""),
                    confidence=float(entity["confidence"] or 0.0),
                    metadata=metadata,
                )
            )

        relationships = [
            Relationship(
                id=int(rel["id"]),
                investigation_id=str(rel["investigation_id"]),
                source_entity_id=int(rel["source_entity_id"]),
                target_entity_id=int(rel["target_entity_id"]),
                relationship_type=str(rel["relationship_type"]),
                evidence=str(rel["evidence"] or ""),
                confidence=float(rel["confidence"] or 0.0),
            )
            for rel in conn.execute(
                "SELECT * FROM relationships WHERE investigation_id = ?",
                (investigation_id,),
            ).fetchall()
        ]

        errors = _json_load(row["errors"], [])
        if not isinstance(errors, list):
            errors = [str(errors)]

        summary = self._summary_from_row(row)
        return Case(
            id=summary.id,
            target=summary.target,
            input_type=summary.input_type,
            scope=summary.scope,
            authorized_use=summary.authorized_use,
            status=summary.status,
            started_at=summary.started_at,
            completed_at=summary.completed_at,
            summary=summary.summary,
            risk_score=summary.risk_score,
            errors=[str(item) for item in errors],
            created_at=str(row["created_at"]),
            findings=findings,
            entities=entities,
            relationships=relationships,
        )
