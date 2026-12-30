"""Typed Ghost 1.0 domain shapes and pure helpers.

Interior code consumes these values. CLI, JSON, SQLite, and environ parsing
happen at the boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

InputType = Literal["username", "email", "phone", "domain", "image", "name", "auto"]
DoctorSeverity = Literal["error", "warn"]

EXPERIMENTAL_MODULES = frozenset({"social", "darkweb"})
DEFAULT_ENABLED_MODULES = ("username", "email", "phone", "domain", "image", "geolocation")
DEFAULT_MODULES_BY_TYPE: dict[str, tuple[str, ...]] = {
    "username": ("username",),
    "email": ("email", "username"),
    "phone": ("phone",),
    "domain": ("domain", "geolocation"),
    "image": ("image",),
    "name": ("username",),
}

CASE_SUMMARY_KEYS = (
    "id",
    "target",
    "input_type",
    "scope",
    "authorized_use",
    "status",
    "started_at",
    "completed_at",
    "risk_score",
    "summary",
)
IMPORT_REQUIRED_KEYS = ("id", "target", "input_type", "status", "started_at")


def is_safe_case_id(case_id: object) -> bool:
    """Return True when ``case_id`` is one path component.

    Integers are accepted. Booleans, empty strings, ``.``, ``..``, path
    separators, NUL, and values whose ``Path(name).name`` is not itself are
    rejected. The helper returns False instead of raising.
    """
    if isinstance(case_id, bool) or not isinstance(case_id, (str, int)):
        return False
    text = str(case_id)
    if not text or text in {".", ".."}:
        return False
    if "/" in text or "\\" in text or "\x00" in text:
        return False
    return Path(text).name == text


def case_id_text(case_id: object) -> str:
    """Normalize a safe case id to the decimal/text form stored in SQLite."""
    return str(case_id)


def detect_input_type(target: str) -> str:
    """Classify a target using the ordered public detection rules."""
    if "@" in target and "." in target:
        return "email"
    compact = target.replace("-", "").replace(" ", "")
    if target.startswith("+") or compact.isdigit():
        return "phone"
    if "." in target and " " not in target:
        last_label = target.rsplit(".", 1)[-1]
        if len(last_label) <= 6:
            return "domain"
    if " " in target:
        return "name"
    return "username"


def default_modules_for(input_type: str, enabled_modules: tuple[str, ...] | list[str]) -> list[str]:
    """Return default collectors for a type, excluding experimental modules."""
    enabled = set(enabled_modules)
    routed = DEFAULT_MODULES_BY_TYPE.get(input_type, DEFAULT_MODULES_BY_TYPE["username"])
    return [name for name in routed if name in enabled and name not in EXPERIMENTAL_MODULES]


@dataclass(frozen=True)
class Entity:
    id: int
    investigation_id: str
    entity_type: str
    value: str
    platform: str
    confidence: float
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "investigation_id": self.investigation_id,
            "entity_type": self.entity_type,
            "value": self.value,
            "platform": self.platform,
            "confidence": self.confidence,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class Relationship:
    id: int
    investigation_id: str
    source_entity_id: int
    target_entity_id: int
    relationship_type: str
    evidence: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "investigation_id": self.investigation_id,
            "source_entity_id": self.source_entity_id,
            "target_entity_id": self.target_entity_id,
            "relationship_type": self.relationship_type,
            "evidence": self.evidence,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class GraphNode:
    id: int
    label: str
    type: str
    platform: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "type": self.type,
            "platform": self.platform,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class GraphLink:
    source: int
    target: int
    type: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "type": self.type,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class Graph:
    nodes: tuple[GraphNode, ...]
    links: tuple[GraphLink, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [node.to_dict() for node in self.nodes],
            "links": [link.to_dict() for link in self.links],
        }


@dataclass(frozen=True)
class CaseSummary:
    id: str
    target: str
    input_type: str
    scope: str
    authorized_use: bool
    status: str
    started_at: str
    completed_at: str | None
    risk_score: float
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "target": self.target,
            "input_type": self.input_type,
            "scope": self.scope,
            "authorized_use": self.authorized_use,
            "status": self.status,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "risk_score": self.risk_score,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class Case:
    id: str
    target: str
    input_type: str
    scope: str
    authorized_use: bool
    status: str
    started_at: str
    completed_at: str | None
    summary: str
    risk_score: float
    errors: list[str]
    created_at: str
    findings: dict[str, Any]
    entities: list[Entity]
    relationships: list[Relationship]

    def to_summary(self) -> CaseSummary:
        return CaseSummary(
            id=self.id,
            target=self.target,
            input_type=self.input_type,
            scope=self.scope,
            authorized_use=self.authorized_use,
            status=self.status,
            started_at=self.started_at,
            completed_at=self.completed_at,
            risk_score=self.risk_score,
            summary=self.summary,
        )

    def to_dict(self) -> dict[str, Any]:
        payload = self.to_summary().to_dict()
        payload.update(
            {
                "errors": list(self.errors),
                "created_at": self.created_at,
                "findings": self.findings,
                "entities": [entity.to_dict() for entity in self.entities],
                "relationships": [rel.to_dict() for rel in self.relationships],
            }
        )
        return payload


@dataclass(frozen=True)
class IngestProvenance:
    tool: str
    tool_version: None
    ingested_at: str
    source_sha256: str
    url: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "tool_version": self.tool_version,
            "ingested_at": self.ingested_at,
            "source_sha256": self.source_sha256,
            "url": self.url,
        }


@dataclass(frozen=True)
class IngestRecord:
    source_format: str
    platform: str
    subject: str
    status: str
    url: str | None
    fields: dict[str, Any]
    tool: str
    source_name: str
    provenance: IngestProvenance


@dataclass(frozen=True)
class IngestFinding:
    records: list[IngestRecord]


@dataclass(frozen=True)
class InvestigationRequest:
    target: str
    input_type: str
    modules: list[str] | None
    scope: str
    authorized_use: bool
    use_ai: bool


REPORT_PROVENANCE_KEYS = (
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
)


@dataclass(frozen=True)
class Correlations:
    identities: list[Any] = field(default_factory=list)
    connections: list[Any] = field(default_factory=list)
    timeline: list[Any] = field(default_factory=list)
    locations: list[Any] = field(default_factory=list)
    ai_insights: Any = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "identities": list(self.identities),
            "connections": list(self.connections),
            "timeline": list(self.timeline),
            "locations": list(self.locations),
            "ai_insights": self.ai_insights,
        }


@dataclass(frozen=True)
class InvestigationResult:
    id: str
    target: str
    input_type: str
    scope: str
    authorized_use: bool
    started_at: str
    completed_at: str | None
    status: str
    findings: dict[str, Any]
    correlations: Correlations
    ai_analysis: dict[str, Any]
    summary: str
    risk_score: float
    errors: list[str]

    def to_dict(self) -> dict[str, Any]:
        correlations = (
            self.correlations.to_dict() if isinstance(self.correlations, Correlations) else dict(self.correlations)
        )
        return {
            "id": self.id,
            "target": self.target,
            "input_type": self.input_type,
            "scope": self.scope,
            "authorized_use": self.authorized_use,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "status": self.status,
            "findings": self.findings,
            "correlations": correlations,
            "ai_analysis": self.ai_analysis,
            "summary": self.summary,
            "risk_score": self.risk_score,
            "errors": list(self.errors),
        }


@dataclass(frozen=True)
class ReportProvenance:
    generated_at: str
    target: str
    input_type: str
    investigation_id: str
    scope: str
    authorized_use: bool
    modules_run: list[str]
    module_count: int
    source_urls: list[str]
    source_url_count: int
    module_errors: dict[str, Any]
    global_errors: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "target": self.target,
            "input_type": self.input_type,
            "investigation_id": self.investigation_id,
            "scope": self.scope,
            "authorized_use": self.authorized_use,
            "modules_run": list(self.modules_run),
            "module_count": self.module_count,
            "source_urls": list(self.source_urls),
            "source_url_count": self.source_url_count,
            "module_errors": dict(self.module_errors),
            "global_errors": list(self.global_errors),
        }


@dataclass(frozen=True)
class Layout:
    home: Path
    data_dir: Path
    investigations_dir: Path
    database_path: Path
    source: str


@dataclass(frozen=True)
class Config:
    openai_api_key: str
    openai_model: str
    hibp_api_key: str
    shodan_api_key: str
    google_api_key: str
    google_cx: str
    twitter_bearer_token: str
    ipinfo_token: str
    hunter_api_key: str
    fullcontact_api_key: str
    host: str
    port: int
    debug: bool
    secret_key: str
    api_token: str
    database_url: str
    rate_limit_requests: int
    rate_limit_period: int
    enabled_modules: tuple[str, ...]
    experimental_modules: frozenset[str]
    request_timeout: int
    max_concurrent_requests: int
    user_agent: str

    def has_api_key(self, key_name: str) -> bool:
        return bool(getattr(self, key_name, ""))


@dataclass(frozen=True)
class DoctorCheck:
    name: str
    ok: bool
    detail: str
    severity: DoctorSeverity

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "severity": self.severity,
        }


@dataclass(frozen=True)
class DoctorReport:
    ok: bool
    error_count: int
    warning_count: int
    checks: tuple[DoctorCheck, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "checks": [check.to_dict() for check in self.checks],
        }
