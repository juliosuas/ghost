"""Case ids from imported files must not steer default export or report paths."""

import json
import sys
import types
from pathlib import Path

import pytest
from click.testing import CliRunner

from ghost.cli import cli
from ghost.domain import is_safe_case_id
from ghost.paths import prepare_storage
from ghost.report import Reporter
from tests.support import store_for

SAMPLE_CASE = Path(__file__).resolve().parents[1] / "examples" / "sample-username-case.json"
UNSAFE_IDS = ["../../escaped", "../../../escaped/nested", "..", ".", "", "a/b", "a\\b", "/abs"]


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("GHOST_HOME", str(home))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return home


def _case(case_id):
    data = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    data["id"] = case_id
    return data


def _store(tmp_path):
    return store_for(tmp_path / "home")


def test_safe_case_ids():
    assert is_safe_case_id("a1b2c3d4-e5f6-4789-8abc-def012345678")
    assert is_safe_case_id("demo.case_1")
    assert is_safe_case_id(12345)
    for bad in UNSAFE_IDS + [None, True, ["x"]]:
        assert not is_safe_case_id(bad), bad


@pytest.mark.parametrize("bad_id", UNSAFE_IDS)
def test_import_rejects_unsafe_id(tmp_path, bad_id):
    case_file = tmp_path / "case.json"
    case_file.write_text(json.dumps(_case(bad_id)), encoding="utf-8")

    result = CliRunner().invoke(cli, ["import", str(case_file)])

    assert result.exit_code != 0
    assert "Nothing was imported" in result.output
    store = _store(tmp_path)
    if isinstance(bad_id, str) and bad_id:
        assert store.get(str(bad_id)) is None


def test_import_accepts_sample_id(tmp_path):
    case_file = tmp_path / "case.json"
    case_file.write_text(SAMPLE_CASE.read_text(encoding="utf-8"), encoding="utf-8")

    result = CliRunner().invoke(cli, ["import", str(case_file)])

    assert result.exit_code == 0, result.output


def test_default_export_refuses_stored_unsafe_id(tmp_path, monkeypatch):
    # Simulate a case stored before the import check existed.
    _store(tmp_path).save_case(_case("../../escaped"))
    cwd = tmp_path / "cwd" / "deep"
    cwd.mkdir(parents=True)
    monkeypatch.chdir(cwd)

    result = CliRunner().invoke(cli, ["export", "../../escaped"])

    assert result.exit_code != 0
    assert "--output" in result.output
    assert not (tmp_path / "escaped.json").exists()
    assert not list(cwd.glob("ghost-case-*"))


def test_export_with_explicit_output_still_works_for_stored_unsafe_id(tmp_path):
    _store(tmp_path).save_case(_case("../../escaped"))
    output = tmp_path / "chosen.json"

    result = CliRunner().invoke(cli, ["export", "../../escaped", "--output", str(output)])

    assert result.exit_code == 0, result.output
    assert json.loads(output.read_text(encoding="utf-8"))["id"] == "../../escaped"


def test_default_export_of_sample_case(tmp_path, monkeypatch):
    _store(tmp_path).save_case(_case("a1b2c3d4-e5f6-4789-8abc-def012345678"))
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["export", "a1b2c3d4"])

    assert result.exit_code == 0, result.output
    assert (tmp_path / "ghost-case-a1b2c3d4-e5f6-4789-8abc-def012345678.json").is_file()


def test_default_report_refuses_stored_unsafe_id(tmp_path):
    layout = prepare_storage({"GHOST_HOME": str(tmp_path / "home")})
    case = _case("../../escaped-report")

    with pytest.raises(ValueError, match="not a safe directory name"):
        Reporter(layout).generate(case, "json")

    assert not (tmp_path / "escaped-report").exists()


def test_default_report_of_safe_id_stays_under_investigations(tmp_path):
    layout = prepare_storage({"GHOST_HOME": str(tmp_path / "home")})

    path = Reporter(layout).generate(_case("safe-id-0000"), "json")

    assert Path(path) == layout.investigations_dir / "safe-id-0000" / "report.json"


def _stub_weasyprint(monkeypatch, available):
    """Pretend weasyprint is installed (writes a stub PDF) or missing."""
    if not available:
        # A None entry in sys.modules makes "from weasyprint import HTML" raise ImportError.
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
def test_default_pdf_report_stays_inside_case_dir(tmp_path, monkeypatch, case_id, weasyprint_available):
    layout = prepare_storage({"GHOST_HOME": str(tmp_path / "home")})
    _stub_weasyprint(monkeypatch, weasyprint_available)
    # A sibling case whose directory the old ".pdf" -> ".html" replacement pointed at.
    other = layout.investigations_dir / "x.html"
    other.mkdir(parents=True)
    (other / "report.html").write_text("untouched", encoding="utf-8")

    path = Reporter(layout).generate(_case(case_id), "pdf")

    case_dir = layout.investigations_dir / case_id
    assert (case_dir / "report.html").is_file()
    if weasyprint_available:
        assert Path(path) == case_dir / "report.pdf"
        assert (case_dir / "report.pdf").read_bytes().startswith(b"%PDF")
    else:
        # Without weasyprint the generator falls back to the intermediate HTML.
        assert Path(path) == case_dir / "report.html"
        assert not (case_dir / "report.pdf").exists()
    assert Path(path).parent == case_dir
    assert sorted(p.name for p in other.iterdir()) == ["report.html"]
    assert (other / "report.html").read_text(encoding="utf-8") == "untouched"


def test_pdf_intermediate_html_ignores_pdf_in_parent_directory(tmp_path, monkeypatch):
    layout = prepare_storage({"GHOST_HOME": str(tmp_path / "home")})
    _stub_weasyprint(monkeypatch, True)
    out_dir = tmp_path / "exports.pdf" / "chosen"
    output = out_dir / "case.pdf"

    path = Reporter(layout).generate(_case("safe-id-0000"), "pdf", output)

    assert Path(path) == output
    assert output.is_file()
    assert (out_dir / "case.html").is_file()
    assert Path(out_dir / "case.html").parent == output.parent
    assert not (tmp_path / "exports.html").exists()
