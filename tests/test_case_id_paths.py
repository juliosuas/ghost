"""Case ids from imported files must not steer default export or report paths."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from ghost.backend.db import get_investigation, init_db, save_investigation
from ghost.core.investigator import GhostInvestigator
from ghost.core.paths import is_safe_case_id
from ghost.ui.cli import cli

SAMPLE_CASE = Path(__file__).resolve().parents[1] / "examples" / "sample-username-case.json"
UNSAFE_IDS = ["../../escaped", "../../../escaped/nested", "..", ".", "", "a/b", "a\\b", "/abs"]


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("GHOST_HOME", str(tmp_path / "home"))
    monkeypatch.setattr("ghost.backend.db.DB_PATH", tmp_path / "home" / "data" / "ghost.db")
    init_db()


def _case(case_id):
    data = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    data["id"] = case_id
    return data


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
    assert get_investigation(bad_id) is None


def test_import_accepts_sample_id(tmp_path):
    case_file = tmp_path / "case.json"
    case_file.write_text(SAMPLE_CASE.read_text(encoding="utf-8"), encoding="utf-8")

    result = CliRunner().invoke(cli, ["import", str(case_file)])

    assert result.exit_code == 0, result.output


def test_default_export_refuses_stored_unsafe_id(tmp_path, monkeypatch):
    # Simulate a case stored before the import check existed.
    save_investigation(_case("../../escaped"))
    cwd = tmp_path / "cwd" / "deep"
    cwd.mkdir(parents=True)
    monkeypatch.chdir(cwd)

    result = CliRunner().invoke(cli, ["export", "../../escaped"])

    assert result.exit_code != 0
    assert "--output" in result.output
    assert not (tmp_path / "escaped.json").exists()
    assert not list(cwd.glob("ghost-case-*"))


def test_export_with_explicit_output_still_works_for_stored_unsafe_id(tmp_path):
    save_investigation(_case("../../escaped"))
    output = tmp_path / "chosen.json"

    result = CliRunner().invoke(cli, ["export", "../../escaped", "--output", str(output)])

    assert result.exit_code == 0, result.output
    assert json.loads(output.read_text(encoding="utf-8"))["id"] == "../../escaped"


def test_default_export_of_sample_case(tmp_path, monkeypatch):
    save_investigation(_case("a1b2c3d4-e5f6-4789-8abc-def012345678"))
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["export", "a1b2c3d4"])

    assert result.exit_code == 0, result.output
    assert (tmp_path / "ghost-case-a1b2c3d4-e5f6-4789-8abc-def012345678.json").is_file()


def test_default_report_refuses_stored_unsafe_id(tmp_path, monkeypatch):
    investigations = tmp_path / "home" / "investigations"
    monkeypatch.setattr("ghost.core.report_generator.INVESTIGATIONS_DIR", investigations)
    case = _case("../../escaped-report")

    with pytest.raises(ValueError, match="not a safe directory name"):
        GhostInvestigator().generate_report(case, "json")

    assert not (tmp_path / "escaped-report").exists()


def test_default_report_of_safe_id_stays_under_investigations(tmp_path, monkeypatch):
    investigations = tmp_path / "home" / "investigations"
    monkeypatch.setattr("ghost.core.report_generator.INVESTIGATIONS_DIR", investigations)

    path = GhostInvestigator().generate_report(_case("safe-id-0000"), "json")

    assert Path(path) == investigations / "safe-id-0000" / "report.json"
