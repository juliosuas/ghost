"""Write investigation reports as JSON, HTML, Markdown, or PDF.

JSON reports always include the frozen provenance key set. HTML uses Jinja
autoescape. Markdown escapes untrusted fields. PDF writes a sibling HTML
file, then WeasyPrint when it is installed.
"""

from __future__ import annotations

import html
import json
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from jinja2 import BaseLoader, Environment, FileSystemLoader, select_autoescape

from ghost1.domain import REPORT_PROVENANCE_KEYS, Case, InvestigationResult, Layout, is_safe_case_id

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE_DIR = PACKAGE_ROOT / "templates"

MARKDOWN_META = "\\`*_{}[]()#+-.!|"

FALLBACK_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Ghost investigation report — {{ investigation.target }}</title>
</head>
<body>
<h1>Ghost investigation report</h1>
<p>Target: {{ investigation.target }}</p>
<p>Type: {{ investigation.input_type }}</p>
<p>ID: {{ investigation.id }}</p>
<p>Status: {{ investigation.status }}</p>
<p>Scope: {{ investigation.scope }}</p>
<p>Authorized: {{ investigation.authorized_use }}</p>
{% if investigation.summary %}<h2>Summary</h2><p>{{ investigation.summary }}</p>{% endif %}
<h2>Findings</h2>
<pre>{{ findings | tojson(indent=2) }}</pre>
{% if investigation.errors %}
<h2>Errors</h2>
<ul>{% for err in investigation.errors %}<li>{{ err }}</li>{% endfor %}</ul>
{% endif %}
<h2>Provenance</h2>
<pre>{{ provenance | tojson(indent=2) }}</pre>
<p>Generated at {{ generated_at }}</p>
</body>
</html>
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def linkable_url(value: Any) -> str | None:
    """Return ``value`` when it is an http(s) URL with a host and no controls."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or " " in text or any(ord(char) < 32 for char in text):
        return None
    parsed = urlparse(text)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return text
    return None


def escape_markdown(value: Any) -> str:
    text = html.escape("" if value is None else str(value), quote=True)
    for char in MARKDOWN_META:
        text = text.replace(char, "\\" + char)
    return text


def _as_mapping(payload: InvestigationResult | Case | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(payload, InvestigationResult):
        return payload.to_dict()
    if isinstance(payload, Case):
        data = payload.to_dict()
        data.setdefault("correlations", {})
        data.setdefault("ai_analysis", {})
        return data
    return dict(payload)


def _collect_source_urls(node: Any, found: set[str]) -> None:
    if isinstance(node, Mapping):
        url = node.get("url")
        if isinstance(url, str) and (url.startswith("http://") or url.startswith("https://")):
            found.add(url)
        for value in node.values():
            _collect_source_urls(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_source_urls(item, found)


def build_provenance(investigation: Mapping[str, Any], *, generated_at: str | None = None) -> dict[str, Any]:
    findings = investigation.get("findings") if isinstance(investigation.get("findings"), Mapping) else {}
    urls: set[str] = set()
    _collect_source_urls(findings, urls)
    source_urls = sorted(urls)
    modules_run = sorted(str(name) for name in findings)
    module_errors: dict[str, Any] = {}
    for name, finding in findings.items():
        if isinstance(finding, Mapping) and "error" in finding:
            module_errors[str(name)] = finding.get("error")
    errors = investigation.get("errors") if isinstance(investigation.get("errors"), list) else []
    provenance = {
        "generated_at": generated_at or utc_now(),
        "target": investigation.get("target"),
        "input_type": investigation.get("input_type"),
        "investigation_id": investigation.get("id"),
        "scope": investigation.get("scope", "") or "",
        "authorized_use": bool(investigation.get("authorized_use", False)),
        "modules_run": modules_run,
        "module_count": len(modules_run),
        "source_urls": source_urls,
        "source_url_count": len(source_urls),
        "module_errors": module_errors,
        "global_errors": list(errors),
    }
    missing = [key for key in REPORT_PROVENANCE_KEYS if key not in provenance]
    if missing:
        raise RuntimeError(f"provenance missing keys: {missing}")
    return provenance


def format_extension(fmt: str) -> str:
    normalized = (fmt or "html").lower()
    if normalized == "json":
        return "json"
    if normalized in {"markdown", "md"}:
        return "md"
    if normalized == "pdf":
        return "pdf"
    return "html"


def default_report_path(layout: Layout, investigation_id: object, fmt: str) -> Path:
    if not is_safe_case_id(investigation_id):
        raise ValueError(f"Case id {investigation_id!r} is not a safe directory name. Pass an explicit output path.")
    return layout.investigations_dir / str(investigation_id) / f"report.{format_extension(fmt)}"


def sibling_html_path(output_path: Path) -> Path:
    return output_path.with_suffix(".html")


def _jinja_env(template_dir: Path | None) -> tuple[Environment, str | None]:
    directory = DEFAULT_TEMPLATE_DIR if template_dir is None else template_dir
    template_file = directory / "report.html"
    if template_file.is_file():
        env = Environment(
            loader=FileSystemLoader(str(directory)),
            autoescape=select_autoescape(enabled_extensions=("html", "htm", "xml"), default_for_string=True),
        )
        env.filters["linkable_url"] = linkable_url
        return env, "report.html"
    env = Environment(loader=BaseLoader(), autoescape=select_autoescape(default_for_string=True, default=True))
    env.filters["linkable_url"] = linkable_url
    return env, None


def render_html(
    investigation: Mapping[str, Any],
    provenance: Mapping[str, Any],
    *,
    template_dir: Path | None = None,
) -> str:
    env, template_name = _jinja_env(template_dir)
    context = {
        "investigation": investigation,
        "findings": investigation.get("findings") or {},
        "correlations": investigation.get("correlations") or {},
        "generated_at": provenance.get("generated_at"),
        "provenance": provenance,
    }
    if template_name is None:
        template = env.from_string(FALLBACK_TEMPLATE)
    else:
        template = env.get_template(template_name)
    return template.render(**context)


def render_markdown(investigation: Mapping[str, Any], provenance: Mapping[str, Any]) -> str:
    findings = investigation.get("findings") if isinstance(investigation.get("findings"), Mapping) else {}
    ingest = findings.get("ingest") if isinstance(findings.get("ingest"), Mapping) else {}
    records = ingest.get("records") if isinstance(ingest.get("records"), list) else []
    other = {name: payload for name, payload in findings.items() if name != "ingest"}
    authorized = "yes" if investigation.get("authorized_use") else "no"
    lines = [
        "# Ghost investigation report",
        "",
        f"- **Target:** {escape_markdown(investigation.get('target'))}",
        f"- **Type:** {escape_markdown(investigation.get('input_type'))}",
        f"- **ID:** {escape_markdown(investigation.get('id'))}",
        f"- **Status:** {escape_markdown(investigation.get('status'))}",
        f"- **Scope:** {escape_markdown(investigation.get('scope') or '')}",
        f"- **Authorized:** {authorized}",
        "",
        "## Summary",
        "",
        escape_markdown(investigation.get("summary") or ""),
        "",
        "## Ingested records",
        "",
    ]
    if records:
        for record in records:
            item = record if isinstance(record, Mapping) else {}
            url = item.get("url")
            href = linkable_url(url)
            platform = escape_markdown(item.get("platform") or "Unknown")
            status = escape_markdown(item.get("status") or "")
            subject = escape_markdown(item.get("subject") or "")
            if href:
                lines.append(f"- {platform} ({status}, {subject}): [{escape_markdown(url)}]({href})")
            elif url:
                lines.append(f"- {platform} ({status}, {subject}): {escape_markdown(url)}")
            else:
                lines.append(f"- {platform} ({status}, {subject})")
    else:
        lines.append("None.")
    lines.extend(
        [
            "",
            "## Other findings",
            "",
            escape_markdown(json.dumps(other, indent=2, default=str, ensure_ascii=False)),
            "",
            "## Errors",
            "",
            escape_markdown(json.dumps(investigation.get("errors") or [], indent=2, default=str)),
            "",
            "## Provenance",
            "",
            escape_markdown(json.dumps(provenance, indent=2, default=str, ensure_ascii=False)),
            "",
        ]
    )
    return "\n".join(lines)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _write_pdf(html_path: Path, pdf_path: Path) -> bool:
    try:
        from weasyprint import HTML
    except ImportError:
        return False
    HTML(filename=str(html_path)).write_pdf(str(pdf_path))
    return True


class Reporter:
    def __init__(self, layout: Layout, template_dir: Path | None = None) -> None:
        self.layout = layout
        self.template_dir = template_dir

    def generate(
        self,
        result_or_case: InvestigationResult | Case | Mapping[str, Any],
        fmt: str = "html",
        output_path: str | Path | None = None,
    ) -> Path:
        investigation = _as_mapping(result_or_case)
        provenance = build_provenance(investigation)
        investigation = dict(investigation)
        investigation["provenance"] = provenance
        normalized = (fmt or "html").lower()

        if output_path is None:
            destination = default_report_path(self.layout, investigation.get("id"), normalized)
        else:
            destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)

        if normalized == "json":
            _write_text(destination, json.dumps(investigation, indent=2, default=str, ensure_ascii=False) + "\n")
            return destination
        if normalized in {"markdown", "md"}:
            _write_text(destination, render_markdown(investigation, provenance))
            return destination
        if normalized == "pdf":
            html_path = sibling_html_path(destination)
            _write_text(html_path, render_html(investigation, provenance, template_dir=self.template_dir))
            if _write_pdf(html_path, destination):
                return destination
            return html_path

        _write_text(destination, render_html(investigation, provenance, template_dir=self.template_dir))
        return destination
