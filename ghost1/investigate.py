"""Investigation pipeline: detect type, run collectors, correlate, analyze.

The pipeline returns an InvestigationResult. It does not write SQLite or
reports. Collector failures are isolated so remaining modules still run.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from ghost1.analyze import SupportsComplete, analyze, correlate, correlations_from_mapping, summarize
from ghost1.collectors.protocol import Collector
from ghost1.domain import (
    Config,
    InvestigationRequest,
    InvestigationResult,
    default_modules_for,
    detect_input_type,
)

ProgressCallback = Callable[[str, str], None]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_module_list(raw: str | None) -> list[str] | None:
    """Split a CLI ``--modules`` value. ``None`` means the flag was omitted."""
    if raw is None:
        return None
    return [part.strip() for part in raw.split(",") if part.strip()]


def resolve_input_type(target: str, input_type: str) -> str:
    if input_type and input_type != "auto":
        return input_type
    return detect_input_type(target)


def select_modules(
    request: InvestigationRequest,
    registry: Mapping[str, Collector],
    enabled_modules: Sequence[str],
) -> list[str]:
    """Choose collectors for a request.

    An explicit module list is opt-in and may include experimental names.
    Unknown names are dropped. Default routing uses ``enabled_modules`` and
    never auto-selects experimental collectors.
    """
    if request.modules is not None:
        selected: list[str] = []
        seen: set[str] = set()
        for name in request.modules:
            if name in registry and name not in seen:
                selected.append(name)
                seen.add(name)
        return selected
    input_type = resolve_input_type(request.target, request.input_type)
    return [name for name in default_modules_for(input_type, enabled_modules) if name in registry]


def _notify(progress: ProgressCallback | None, stage: str, detail: str) -> None:
    if progress is not None:
        progress(stage, detail)


async def _run_collector(
    name: str,
    collector: Collector,
    target: str,
    input_type: str,
) -> tuple[str, dict[str, Any], str | None]:
    try:
        finding = await collector.collect(target, input_type)
        if not isinstance(finding, dict):
            return name, {"error": "collector returned a non-object finding"}, f"{name}: invalid finding"
        return name, finding, None
    except Exception as exc:
        message = str(exc) or exc.__class__.__name__
        return name, {"error": message}, f"{name}: {message}"


async def investigate_async(
    request: InvestigationRequest,
    registry: Mapping[str, Collector],
    config: Config,
    *,
    llm: SupportsComplete | None = None,
    progress: ProgressCallback | None = None,
    investigation_id: str | None = None,
    clock: Callable[[], str] | None = None,
) -> InvestigationResult:
    now = clock or utc_now
    started_at = now()
    input_type = resolve_input_type(request.target, request.input_type)
    modules = select_modules(request, registry, config.enabled_modules)
    findings: dict[str, Any] = {}
    errors: list[str] = []

    _notify(progress, "collector", f"Running {len(modules)} modules")
    if modules:
        results = await asyncio.gather(
            *[_run_collector(name, registry[name], request.target, input_type) for name in modules]
        )
        for name, finding, error in results:
            findings[name] = finding
            if error:
                errors.append(error)
            _notify(progress, name, f"{name} complete")

    correlations_payload: dict[str, Any]
    try:
        _notify(progress, "correlator", "Correlating findings")
        correlations_payload = correlate(findings, config, use_ai=request.use_ai, llm=llm)
    except Exception as exc:
        errors.append(f"correlation: {exc}")
        correlations_payload = {
            "identities": [],
            "connections": [],
            "timeline": [],
            "locations": [],
            "ai_insights": {},
        }

    analysis: dict[str, Any]
    try:
        _notify(progress, "ai", "Running AI analysis")
        analysis = analyze(
            request.target,
            input_type,
            findings,
            correlations_payload,
            config,
            use_ai=request.use_ai,
            llm=llm,
        )
    except Exception as exc:
        errors.append(f"analysis: {exc}")
        analysis = {"risk_score": 0.1, "error": str(exc)}

    risk_score = analysis.get("risk_score", 0.1)
    try:
        risk_score = float(risk_score)
    except (TypeError, ValueError):
        risk_score = 0.1

    summary = ""
    try:
        _notify(progress, "summarizer", "Generating summary")
        summary = summarize(
            {
                "target": request.target,
                "input_type": input_type,
                "risk_score": risk_score,
                "findings": findings,
                "errors": errors,
            },
            config,
            use_ai=request.use_ai,
            llm=llm,
        )
    except Exception as exc:
        errors.append(f"summary: {exc}")
        summary = f"Investigation of {input_type} target: {request.target}"

    return InvestigationResult(
        id=investigation_id or str(uuid.uuid4()),
        target=request.target,
        input_type=input_type,
        scope=request.scope,
        authorized_use=request.authorized_use,
        started_at=started_at,
        completed_at=now(),
        status="completed",
        findings=findings,
        correlations=correlations_from_mapping(correlations_payload),
        ai_analysis=analysis,
        summary=summary,
        risk_score=risk_score,
        errors=errors,
    )


def investigate(
    request: InvestigationRequest,
    registry: Mapping[str, Collector],
    config: Config,
    *,
    llm: SupportsComplete | None = None,
    progress: ProgressCallback | None = None,
    investigation_id: str | None = None,
    clock: Callable[[], str] | None = None,
) -> InvestigationResult:
    return asyncio.run(
        investigate_async(
            request,
            registry,
            config,
            llm=llm,
            progress=progress,
            investigation_id=investigation_id,
            clock=clock,
        )
    )
