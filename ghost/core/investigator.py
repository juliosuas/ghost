"""Investigation engine for Ghost case files."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

from ghost.ai.analyzer import AIAnalyzer
from ghost.ai.summarizer import Summarizer
from ghost.core.config import Config, config
from ghost.core.correlator import Correlator
from ghost.core.models import Case
from ghost.core.report_generator import ReportGenerator
from ghost.modules.registry import build_collectors

EXPERIMENTAL_MODULES = frozenset({"social", "darkweb"})

INPUT_TYPE_MODULES = {
    "username": ["username"],
    "email": ["email", "username"],
    "phone": ["phone"],
    "domain": ["domain", "geolocation"],
    "image": ["image"],
    "name": ["username"],
    "auto": [],
}


def _detect_input_type(target: str) -> str:
    if "@" in target and "." in target:
        return "email"
    if target.startswith("+") or target.replace("-", "").replace(" ", "").isdigit():
        return "phone"
    if "." in target and " " not in target and len(target.split(".")[-1]) <= 6:
        return "domain"
    if " " in target:
        return "name"
    return "username"


class Investigation:
    """In-memory investigation. Serializes through Case."""

    def __init__(self, target: str, input_type: str, scope: str = "", authorized_use: bool = False):
        self.id = str(uuid.uuid4())
        self.target = target
        self.input_type = input_type
        self.scope = scope
        self.authorized_use = authorized_use
        self.started_at = datetime.now(timezone.utc)
        self.completed_at: datetime | None = None
        self.status = "pending"
        self.findings: dict = {}
        self.correlations: dict = {}
        self.ai_analysis: dict = {}
        self.summary: str = ""
        self.risk_score: float = 0.0
        self.errors: list = []

    def to_dict(self) -> dict:
        return Case(
            id=self.id,
            target=self.target,
            input_type=self.input_type,
            scope=self.scope,
            authorized_use=self.authorized_use,
            status=self.status,
            started_at=self.started_at.isoformat(),
            completed_at=self.completed_at.isoformat() if self.completed_at else None,
            summary=self.summary,
            risk_score=self.risk_score,
            errors=list(self.errors),
            findings=self.findings,
            correlations=self.correlations,
            ai_analysis=self.ai_analysis,
        ).to_dict()


class GhostInvestigator:
    """Runs collectors, correlation, analysis, and summary for one case."""

    def __init__(
        self,
        config_override: Config | None = None,
        collectors=None,
        store=None,
        report_generator: ReportGenerator | None = None,
    ):
        self.config = config_override or config
        self.collectors = collectors or build_collectors(self.config)
        self.correlator = Correlator(self.config)
        self.analyzer = AIAnalyzer(self.config)
        self.summarizer = Summarizer(self.config)
        self.report_generator = report_generator or ReportGenerator()
        self.store = store
        self._progress_callback = None

    def set_progress_callback(self, callback):
        self._progress_callback = callback

    def _report_progress(self, module: str, status: str, detail: str = ""):
        if self._progress_callback:
            self._progress_callback(module, status, detail)

    def selected_collectors(self, input_type: str, modules: list | None) -> list[str]:
        if modules:
            return [name.strip() for name in modules if isinstance(name, str) and name.strip() in self.collectors]
        return [name for name in INPUT_TYPE_MODULES.get(input_type, []) if name in self.config.enabled_modules]

    def investigate(
        self,
        target: str,
        input_type: str = "auto",
        modules: list | None = None,
        scope: str = "",
        authorized_use: bool = False,
    ) -> Investigation:
        return asyncio.run(self.investigate_async(target, input_type, modules, scope, authorized_use))

    async def investigate_async(
        self,
        target: str,
        input_type: str = "auto",
        modules: list | None = None,
        scope: str = "",
        authorized_use: bool = False,
    ) -> Investigation:
        if input_type == "auto":
            input_type = _detect_input_type(target)

        investigation = Investigation(target, input_type, scope=scope, authorized_use=authorized_use)
        investigation.status = "running"
        names = self.selected_collectors(input_type, modules)

        self._report_progress("collector", "start", f"Running {len(names)} modules")
        await asyncio.gather(*(self._collect(name, target, input_type, investigation) for name in names))

        await self._correlate(investigation)
        await self._analyze(target, input_type, investigation)
        await self._summarize(investigation)

        investigation.status = "completed"
        investigation.completed_at = datetime.now(timezone.utc)
        self._report_progress("complete", "done", "Investigation complete")
        return investigation

    async def _collect(self, name: str, target: str, input_type: str, investigation: Investigation) -> None:
        self._report_progress(name, "running", f"Scanning {name}")
        try:
            result = await self.collectors[name].collect(target, input_type)
            investigation.findings[name] = result.as_finding()
            self._report_progress(name, "done", f"{name} complete")
        except Exception as exc:
            investigation.errors.append(f"{name}: {exc}")
            investigation.findings[name] = {"error": str(exc)}
            self._report_progress(name, "error", str(exc))

    async def _correlate(self, investigation: Investigation) -> None:
        self._report_progress("correlator", "start", "Correlating findings")
        try:
            investigation.correlations = await self.correlator.correlate(investigation.findings)
        except Exception as exc:
            investigation.errors.append(f"Correlation error: {exc}")

    async def _analyze(self, target: str, input_type: str, investigation: Investigation) -> None:
        self._report_progress("ai", "start", "Running AI analysis")
        try:
            investigation.ai_analysis = await self.analyzer.analyze(
                target, input_type, investigation.findings, investigation.correlations
            )
            investigation.risk_score = investigation.ai_analysis.get("risk_score", 0.0)
        except Exception as exc:
            investigation.errors.append(f"AI analysis error: {exc}")

    async def _summarize(self, investigation: Investigation) -> None:
        self._report_progress("summarizer", "start", "Generating summary")
        try:
            investigation.summary = await self.summarizer.summarize(investigation)
        except Exception as exc:
            investigation.errors.append(f"Summary error: {exc}")

    def generate_report(self, investigation: Investigation, format: str = "html", output_path: str = None) -> str:
        return self.report_generator.generate(investigation, format, output_path)
