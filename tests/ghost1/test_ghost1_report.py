"""Report provenance, escaping, default paths, and PDF fallback."""

from __future__ import annotations

import json
import sys
import types
from html.parser import HTMLParser
from pathlib import Path

import pytest

from ghost1.domain import REPORT_PROVENANCE_KEYS
from ghost1.paths import prepare_storage
from ghost1.report import Reporter, build_provenance, linkable_url

SAMPLE_CASE = Path(__file__).resolve().parents[2] / "examples" / "sample-username-case.json"
XSS_NAME = "<script>alert(1)</script>"
JS_URL = "javascript:alert(document.domain)"
MD_NAME = "[click](javascript:alert(1))"


class _TagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.attrs: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        self.attrs.extend(attrs)


def _reporter(tmp_path: Path) -> Reporter:
    layout = prepare_storage({"GHOST_HOME": str(tmp_path / "home")})
    return Reporter(layout)


def _sample() -> dict:
    return json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))


def test_json_report_has_frozen_provenance_keys(tmp_path):
    reporter = _reporter(tmp_path)
    output = tmp_path / "report.json"
    path = reporter.generate(_sample(), "json", output)
    report = json.loads(path.read_text(encoding="utf-8"))
    provenance = report["provenance"]
    assert set(provenance) == set(REPORT_PROVENANCE_KEYS)
    assert provenance["modules_run"] == ["username"]
    assert provenance["module_count"] == 1
    assert provenance["source_url_count"] == 3
    assert provenance["authorized_use"] is True
    assert provenance["investigation_id"] == report["id"]
    assert provenance["module_errors"] == {}


def test_module_errors_are_recorded_in_provenance():
    investigation = {
        "id": "safe-id-0000",
        "target": "demo_user",
        "input_type": "username",
        "findings": {"social": {"error": "rate limited"}, "username": {"profiles": []}},
        "errors": ["social: rate limited"],
    }
    provenance = build_provenance(investigation, generated_at="2026-12-30T00:00:00+00:00")
    assert provenance["modules_run"] == ["social", "username"]
    assert provenance["module_errors"] == {"social": "rate limited"}
    assert provenance["global_errors"] == ["social: rate limited"]


def test_default_path_stays_under_investigations(tmp_path):
    reporter = _reporter(tmp_path)
    path = reporter.generate(_sample(), "json")
    expected = reporter.layout.investigations_dir / "a1b2c3d4-e5f6-4789-8abc-def012345678" / "report.json"
    assert path == expected
    assert path.is_file()


def test_unsafe_id_requires_explicit_output(tmp_path):
    reporter = _reporter(tmp_path)
    case = _sample()
    case["id"] = "../../escaped-report"
    with pytest.raises(ValueError, match="not a safe directory name"):
        reporter.generate(case, "json")
    output = tmp_path / "chosen.json"
    written = reporter.generate(case, "json", output)
    assert written == output
    assert json.loads(output.read_text(encoding="utf-8"))["id"] == "../../escaped-report"


def test_html_and_markdown_escape_untrusted_fields(tmp_path):
    reporter = _reporter(tmp_path)
    case = _sample()
    case["findings"] = {
        "ingest": {
            "records": [
                {
                    "platform": XSS_NAME,
                    "status": "Claimed",
                    "subject": "demo_user",
                    "url": JS_URL,
                    "tool": "sherlock",
                    "fields": {},
                },
                {
                    "platform": MD_NAME,
                    "status": "Claimed",
                    "subject": "demo_user",
                    "url": "https://example.com/demo_user",
                    "tool": "sherlock",
                    "fields": {},
                },
            ]
        }
    }
    html_path = tmp_path / "report.html"
    md_path = tmp_path / "report.md"
    reporter.generate(case, "html", html_path)
    reporter.generate(case, "markdown", md_path)
    html_out = html_path.read_text(encoding="utf-8")
    md_out = md_path.read_text(encoding="utf-8")

    collector = _TagCollector()
    collector.feed(html_out)
    assert "script" not in collector.tags
    hrefs = [value for name, value in collector.attrs if name.lower() == "href"]
    assert all(not str(value).lower().startswith("javascript:") for value in hrefs)
    assert "https://example.com/demo_user" in hrefs
    assert JS_URL in html_out
    assert "&lt;script&gt;" in html_out

    assert "<script>" not in md_out
    assert "](javascript:" not in md_out
    assert "\\[click\\]" in md_out
    assert "javascript:alert" in md_out


def test_linkable_url_rejects_javascript_and_spaces():
    assert linkable_url("https://example.com/demo_user") == "https://example.com/demo_user"
    assert linkable_url("javascript:alert(1)") is None
    assert linkable_url("https://example.com/demo user") is None


def _stub_weasyprint(monkeypatch, available: bool) -> None:
    if not available:
        monkeypatch.setitem(sys.modules, "weasyprint", None)
        return

    class _HTML:
        def __init__(self, filename=None, **kwargs):
            self.filename = filename

        def write_pdf(self, target):
            Path(target).write_bytes(b"%PDF-1.4 stub")

    module = types.ModuleType("weasyprint")
    module.HTML = _HTML
    monkeypatch.setitem(sys.modules, "weasyprint", module)


@pytest.mark.parametrize("weasyprint_available", [True, False])
@pytest.mark.parametrize("case_id", ["safe-id-0000", "x.pdf"])
def test_default_pdf_stays_inside_case_dir(tmp_path, monkeypatch, case_id, weasyprint_available):
    reporter = _reporter(tmp_path)
    _stub_weasyprint(monkeypatch, weasyprint_available)
    other = reporter.layout.investigations_dir / "x.html"
    other.mkdir(parents=True)
    (other / "report.html").write_text("untouched", encoding="utf-8")
    case = _sample()
    case["id"] = case_id
    path = reporter.generate(case, "pdf")
    case_dir = reporter.layout.investigations_dir / case_id
    assert (case_dir / "report.html").is_file()
    if weasyprint_available:
        assert path == case_dir / "report.pdf"
        assert path.read_bytes().startswith(b"%PDF")
    else:
        assert path == case_dir / "report.html"
        assert not (case_dir / "report.pdf").exists()
    assert (other / "report.html").read_text(encoding="utf-8") == "untouched"


def test_pdf_sibling_html_ignores_pdf_in_parent_directory(tmp_path, monkeypatch):
    reporter = _reporter(tmp_path)
    _stub_weasyprint(monkeypatch, True)
    output = tmp_path / "exports.pdf" / "chosen" / "case.pdf"
    path = reporter.generate(_sample(), "pdf", output)
    assert path == output
    assert (output.parent / "case.html").is_file()
    assert not (tmp_path / "exports.html").exists()


def test_fallback_template_includes_provenance(tmp_path):
    layout = prepare_storage({"GHOST_HOME": str(tmp_path / "home")})
    reporter = Reporter(layout, template_dir=tmp_path / "missing-templates")
    output = tmp_path / "fallback.html"
    reporter.generate(_sample(), "html", output)
    text = output.read_text(encoding="utf-8")
    assert "Provenance" in text
    assert "demo_user" in text


def test_unknown_format_falls_through_to_html(tmp_path):
    reporter = _reporter(tmp_path)
    output = tmp_path / "report.out"
    path = reporter.generate(_sample(), "xml", output)
    assert path == output
    assert output.read_text(encoding="utf-8").lstrip().startswith("<!DOCTYPE html>")
