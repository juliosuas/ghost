"""CLI list/show/export/import/delete against a temp GHOST_HOME."""

from __future__ import annotations

import json

import pytest

from tests.ghost1.conftest import SAMPLE_CASE, SAMPLE_CASE_ID, load_json_output, run_ghost

UNSAFE_IDS = ["../../escaped", "..", ".", "a/b", "a\\b"]


def test_help_lists_case_commands(ghost_home):
    result = run_ghost(["--help"], home=ghost_home)
    assert result.returncode == 0, result.stderr
    for command in (
        "investigate",
        "interactive",
        "doctor",
        "list",
        "show",
        "export",
        "import",
        "ingest",
        "delete",
    ):
        assert command in result.stdout
    for flag in ("--type", "--modules", "--output", "--format", "--no-ai", "--scope", "--authorized"):
        assert flag in result.stdout


def test_list_on_fresh_home_is_empty_json(ghost_home):
    result = run_ghost(["list", "--json"], home=ghost_home)
    assert result.returncode == 0, result.stderr
    assert load_json_output(result) == []
    assert (ghost_home / "data" / "ghost.db").is_file()


def test_empty_human_list_message(ghost_home):
    result = run_ghost(["list"], home=ghost_home)
    assert result.returncode == 0, result.stderr
    assert "No saved investigations yet." in result.stdout


def test_import_sample_show_export_delete_round_trip(ghost_home, tmp_path):
    imported = run_ghost(["import", str(SAMPLE_CASE)], home=ghost_home)
    assert imported.returncode == 0, imported.stdout + imported.stderr
    assert SAMPLE_CASE_ID in imported.stdout

    listed = load_json_output(run_ghost(["list", "--json"], home=ghost_home))
    assert len(listed) == 1
    assert listed[0]["id"] == SAMPLE_CASE_ID
    assert listed[0]["target"] == "demo_user"
    assert listed[0]["authorized_use"] is True
    assert listed[0]["scope"] == "authorized self-audit demo"

    shown = run_ghost(["show", "a1b2c3d4", "--json"], home=ghost_home)
    assert shown.returncode == 0, shown.stderr
    case = load_json_output(shown)
    assert case["id"] == SAMPLE_CASE_ID
    assert case["target"] == "demo_user"
    assert case["findings"]["username"]["found_count"] == 3
    assert case["findings"]["username"]["platforms_checked"] == 70
    assert "correlations" not in case
    assert "ai_analysis" not in case
    assert "provenance" not in case

    human = run_ghost(["show", "a1b2c3d4"], home=ghost_home)
    assert human.returncode == 0, human.stderr
    assert "demo_user" in human.stdout
    assert "1 nodes, 0 links" in human.stdout

    export_path = tmp_path / "exported-case.json"
    exported = run_ghost(["export", SAMPLE_CASE_ID, "--output", str(export_path)], home=ghost_home)
    assert exported.returncode == 0, exported.stderr
    payload = json.loads(export_path.read_text(encoding="utf-8"))
    assert payload["id"] == SAMPLE_CASE_ID
    assert payload["authorized_use"] is True

    other_home = tmp_path / "round-trip-home"
    other_home.mkdir()
    reimported = run_ghost(["import", str(export_path)], home=other_home)
    assert reimported.returncode == 0, reimported.stdout + reimported.stderr
    restored = load_json_output(run_ghost(["show", SAMPLE_CASE_ID, "--json"], home=other_home))
    assert restored["target"] == "demo_user"
    assert restored["findings"]["username"]["found_count"] == 3

    deleted = run_ghost(["delete", SAMPLE_CASE_ID, "--yes"], home=ghost_home)
    assert deleted.returncode == 0, deleted.stdout + deleted.stderr
    assert load_json_output(run_ghost(["list", "--json"], home=ghost_home)) == []


def test_default_export_writes_named_file(ghost_home, tmp_path):
    assert run_ghost(["import", str(SAMPLE_CASE)], home=ghost_home).returncode == 0
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    result = run_ghost(["export", "a1b2c3d4"], home=ghost_home, cwd=cwd)
    assert result.returncode == 0, result.stderr
    written = cwd / f"ghost-case-{SAMPLE_CASE_ID}.json"
    assert written.is_file()
    assert json.loads(written.read_text(encoding="utf-8"))["id"] == SAMPLE_CASE_ID


def test_import_without_replace_fails_when_case_exists(ghost_home):
    assert run_ghost(["import", str(SAMPLE_CASE)], home=ghost_home).returncode == 0
    again = run_ghost(["import", str(SAMPLE_CASE)], home=ghost_home)
    assert again.returncode != 0
    assert "already exists" in (again.stdout + again.stderr)
    replaced = run_ghost(["import", str(SAMPLE_CASE), "--replace"], home=ghost_home)
    assert replaced.returncode == 0, replaced.stdout + replaced.stderr


def test_malformed_json_import_fails_cleanly(ghost_home, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    result = run_ghost(["import", str(bad)], home=ghost_home)
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Invalid JSON case file" in combined
    assert "Traceback" not in combined
    assert load_json_output(run_ghost(["list", "--json"], home=ghost_home)) == []


def test_non_object_json_is_missing_required_fields(ghost_home, tmp_path):
    case_file = tmp_path / "array.json"
    case_file.write_text("[]", encoding="utf-8")
    result = run_ghost(["import", str(case_file)], home=ghost_home)
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "missing: id, input_type, started_at, status, target" in combined
    assert load_json_output(run_ghost(["list", "--json"], home=ghost_home)) == []


def test_import_missing_required_fields_fails_cleanly(ghost_home, tmp_path):
    incomplete = tmp_path / "incomplete.json"
    incomplete.write_text(json.dumps({"id": "safe-id-0001", "target": "demo_user"}), encoding="utf-8")
    result = run_ghost(["import", str(incomplete)], home=ghost_home)
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "missing:" in combined
    assert "Traceback" not in combined
    assert load_json_output(run_ghost(["list", "--json"], home=ghost_home)) == []


def test_missing_completed_at_fails_cleanly(ghost_home, tmp_path):
    payload = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    del payload["completed_at"]
    case_file = tmp_path / "no-completed.json"
    case_file.write_text(json.dumps(payload), encoding="utf-8")
    result = run_ghost(["import", str(case_file)], home=ghost_home)
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "completed_at" in combined
    assert "Traceback" not in combined
    assert load_json_output(run_ghost(["list", "--json"], home=ghost_home)) == []


def test_null_completed_at_imports(ghost_home, tmp_path):
    payload = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    payload["completed_at"] = None
    case_file = tmp_path / "null-completed.json"
    case_file.write_text(json.dumps(payload), encoding="utf-8")
    result = run_ghost(["import", str(case_file)], home=ghost_home)
    assert result.returncode == 0, result.stdout + result.stderr
    shown = load_json_output(run_ghost(["show", SAMPLE_CASE_ID, "--json"], home=ghost_home))
    assert shown["completed_at"] is None


@pytest.mark.parametrize("bad_id", UNSAFE_IDS)
def test_unsafe_case_id_is_rejected(ghost_home, tmp_path, bad_id):
    payload = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    payload["id"] = bad_id
    case_file = tmp_path / "unsafe.json"
    case_file.write_text(json.dumps(payload), encoding="utf-8")
    result = run_ghost(["import", str(case_file)], home=ghost_home)
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Nothing was imported" in combined
    assert "Traceback" not in combined
    assert load_json_output(run_ghost(["list", "--json"], home=ghost_home)) == []


def test_integer_id_imports_as_decimal_text(ghost_home, tmp_path):
    payload = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    payload["id"] = 12345
    case_file = tmp_path / "int-id.json"
    case_file.write_text(json.dumps(payload), encoding="utf-8")
    result = run_ghost(["import", str(case_file)], home=ghost_home)
    assert result.returncode == 0, result.stdout + result.stderr
    shown = load_json_output(run_ghost(["show", "12345", "--json"], home=ghost_home))
    assert shown["id"] == "12345"


def test_show_unknown_id_fails(ghost_home):
    result = run_ghost(["show", "missing-id"], home=ghost_home)
    assert result.returncode != 0
    assert "No investigation found" in (result.stdout + result.stderr)


def test_unsupported_database_url_fails_cleanly(ghost_home):
    result = run_ghost(
        ["list", "--json"],
        home=ghost_home,
        extra_env={"DATABASE_URL": "postgresql://localhost/ghost"},
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Unsupported DATABASE_URL scheme 'postgresql'" in combined
    assert "Traceback" not in combined


def test_delete_without_yes_on_non_tty_leaves_case(ghost_home):
    assert run_ghost(["import", str(SAMPLE_CASE)], home=ghost_home).returncode == 0
    result = run_ghost(["delete", SAMPLE_CASE_ID], home=ghost_home)
    assert result.returncode != 0
    listed = load_json_output(run_ghost(["list", "--json"], home=ghost_home))
    assert len(listed) == 1


def test_investigate_help_lists_flags(ghost_home):
    result = run_ghost(["investigate", "--help"], home=ghost_home)
    assert result.returncode == 0, result.stderr
    for flag in ("--type", "--modules", "--output", "--format", "--no-ai", "--scope", "--authorized"):
        assert flag in result.stdout
    assert "TARGET" in result.stdout


def test_doctor_help_names_exposure_gates(ghost_home):
    result = run_ghost(["doctor", "--help"], home=ghost_home)
    assert result.returncode == 0, result.stderr
    for needle in ("GHOST_SECRET_KEY", "GHOST_HOST", "GHOST_API_TOKEN", "investigate"):
        assert needle in result.stdout
    token_lines = [line for line in result.stdout.splitlines() if "GHOST_API_TOKEN" in line]
    assert token_lines
    assert token_lines[0].strip().startswith("GHOST_API_TOKEN")


def test_interactive_help(ghost_home):
    result = run_ghost(["interactive", "--help"], home=ghost_home)
    assert result.returncode == 0, result.stderr
