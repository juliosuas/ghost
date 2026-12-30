"""Typed case-file models and import validation.

JSON and SQLite payloads stay dicts at the edges. ``Case.from_mapping`` is
the only parser for a portable Ghost case file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ghost.core.paths import is_safe_case_id

REQUIRED_IMPORT_KEYS = ("id", "target", "input_type", "status", "started_at", "completed_at")


class CaseFileError(ValueError):
    """A case file cannot be stored. Nothing was imported."""


@dataclass
class Case:
    """One investigation case file."""

    id: str
    target: str
    input_type: str
    scope: str = ""
    authorized_use: bool = False
    status: str = "pending"
    started_at: str = ""
    completed_at: str | None = None
    summary: str = ""
    risk_score: float = 0.0
    errors: list[str] = field(default_factory=list)
    findings: dict[str, Any] = field(default_factory=dict)
    correlations: dict[str, Any] = field(default_factory=dict)
    ai_analysis: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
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
            "correlations": self.correlations,
            "ai_analysis": self.ai_analysis,
            "summary": self.summary,
            "risk_score": self.risk_score,
            "errors": self.errors,
        }

    @classmethod
    def from_mapping(cls, data: object) -> Case:
        """Parse a portable case mapping or raise CaseFileError."""
        reason = case_shape_error(data)
        if reason:
            raise CaseFileError(reason)
        assert isinstance(data, dict)
        case_id = data["id"]
        return cls(
            id=str(case_id) if not isinstance(case_id, str) else case_id,
            target=data["target"],
            input_type=data["input_type"],
            scope=data.get("scope", "") or "",
            authorized_use=bool(data.get("authorized_use", False)),
            status=data["status"],
            started_at=data["started_at"],
            completed_at=data.get("completed_at"),
            summary=data.get("summary", "") or "",
            risk_score=float(data.get("risk_score", 0.0) or 0.0),
            errors=list(data.get("errors", []) or []),
            findings=dict(data.get("findings", {}) or {}),
            correlations=dict(data.get("correlations", {}) or {}),
            ai_analysis=dict(data.get("ai_analysis", {}) or {}),
        )


def case_shape_error(data: object) -> str | None:
    """Return why a case mapping cannot be stored, or None when it can.

    Extra keys are allowed. Integer ids are allowed. ``completed_at`` may be
    null. Nested collections that storage walks must have the types storage
    already assumes.
    """
    if not isinstance(data, dict):
        return "expected a JSON object"

    missing = [key for key in REQUIRED_IMPORT_KEYS if key not in data]
    if missing:
        return f"missing: {', '.join(missing)}"

    for key in ("id", "target", "input_type", "status", "started_at"):
        value = data[key]
        if key == "id" and isinstance(value, int) and not isinstance(value, bool):
            continue
        if not isinstance(value, str):
            return f"{key} must be a string"

    if not is_safe_case_id(data["id"]):
        return "id must be a single file name (no path separators, '.' or '..')"

    if data.get("completed_at") is not None and not isinstance(data.get("completed_at"), str):
        return "completed_at must be a string or null"

    risk = data.get("risk_score", 0.0)
    if isinstance(risk, bool) or not isinstance(risk, (int, float)):
        return "risk_score must be a number"

    if "authorized_use" in data and not isinstance(data["authorized_use"], bool):
        return "authorized_use must be a boolean"

    findings = data.get("findings", {})
    if not isinstance(findings, dict):
        return "findings must be an object"
    for module_name, payload in findings.items():
        if not isinstance(payload, dict):
            return f"findings.{module_name} must be an object"
        profiles = payload.get("profiles", [])
        if not isinstance(profiles, list) or not all(isinstance(item, dict) for item in profiles):
            return f"findings.{module_name}.profiles must be a list of objects"

    email_data = findings.get("email", {})
    if email_data:
        breaches = email_data.get("breaches", {})
        if not isinstance(breaches, dict):
            return "findings.email.breaches must be an object"
        breach_list = breaches.get("breaches", [])
        if not isinstance(breach_list, list) or not all(isinstance(item, dict) for item in breach_list):
            return "findings.email.breaches.breaches must be a list of objects"

    correlations = data.get("correlations", {})
    if not isinstance(correlations, dict):
        return "correlations must be an object"
    for key in ("identities", "locations"):
        items = correlations.get(key, [])
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            return f"correlations.{key} must be a list of objects"
    return None
