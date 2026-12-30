"""Case-file CLI: list, show, export, import, delete, and isolation."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.parity.conftest import SAMPLE_CASE, SAMPLE_CASE_ID, load_json_output, run_cli, user_data_marker

UNSAFE_IDS = ["../../escaped", "..", ".", "a/b", "a\\b"]


def test_list_on_fresh_home_is_empty_json(cli, ghost_home):
    result = cli(["list", "--json"])
    assert result.returncode == 0, result.stderr
    assert load_json_output(result) == []
    assert (ghost_home / "data" / "ghost.db").is_file()


def test_import_sample_show_export_round_trip(cli, ghost_home, tmp_path):
    imported = cli(["import", str(SAMPLE_CASE)])
    assert imported.returncode == 0, imported.stdout + imported.stderr
    assert SAMPLE_CASE_ID in imported.stdout

    listed = load_json_output(cli(["list", "--json"]))
    assert len(listed) == 1
    assert listed[0]["id"] == SAMPLE_CASE_ID
    assert listed[0]["target"] == "demo_user"
    assert listed[0]["authorized_use"] is True
    assert listed[0]["scope"] == "authorized self-audit demo"

    shown = cli(["show", "a1b2c3d4", "--json"])
    assert shown.returncode == 0, shown.stderr
    case = load_json_output(shown)
    assert case["id"] == SAMPLE_CASE_ID
    assert case["target"] == "demo_user"
    assert case["input_type"] == "username"
    assert case["authorized_use"] is True
    assert case["scope"] == "authorized self-audit demo"
    assert case["findings"]["username"]["found_count"] == 3
    urls = [profile["url"] for profile in case["findings"]["username"]["profiles"]]
    assert urls == [
        "https://github.example.com/demo_user",
        "https://gitlab.example.com/demo_user",
        "https://reddit.example.com/user/demo_user",
    ]

    export_path = tmp_path / "exported-case.json"
    exported = cli(["export", SAMPLE_CASE_ID, "--output", str(export_path)])
    assert exported.returncode == 0, exported.stderr
    payload = json.loads(export_path.read_text(encoding="utf-8"))
    assert payload["id"] == SAMPLE_CASE_ID
    assert payload["target"] == "demo_user"
    assert payload["scope"] == "authorized self-audit demo"
    assert payload["authorized_use"] is True
    assert payload["findings"]["username"]["platforms_checked"] == 70

    other_home = tmp_path / "round-trip-home"
    other_home.mkdir()
    reimported = run_cli(["import", str(export_path)], home=other_home)
    assert reimported.returncode == 0, reimported.stdout + reimported.stderr
    restored = load_json_output(run_cli(["show", SAMPLE_CASE_ID, "--json"], home=other_home))
    assert restored["target"] == "demo_user"
    assert restored["findings"]["username"]["found_count"] == 3


def test_default_export_writes_named_file(cli, ghost_home, tmp_path):
    assert cli(["import", str(SAMPLE_CASE)]).returncode == 0
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    result = cli(["export", "a1b2c3d4"], cwd=cwd)
    assert result.returncode == 0, result.stderr
    written = cwd / f"ghost-case-{SAMPLE_CASE_ID}.json"
    assert written.is_file()
    assert json.loads(written.read_text(encoding="utf-8"))["id"] == SAMPLE_CASE_ID


def test_import_without_replace_fails_when_case_exists(cli):
    assert cli(["import", str(SAMPLE_CASE)]).returncode == 0
    again = cli(["import", str(SAMPLE_CASE)])
    assert again.returncode != 0
    assert "already exists" in (again.stdout + again.stderr)
    replaced = cli(["import", str(SAMPLE_CASE), "--replace"])
    assert replaced.returncode == 0, replaced.stdout + replaced.stderr


def test_malformed_json_import_fails_cleanly(cli, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    result = cli(["import", str(bad)])
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Invalid JSON case file" in combined
    assert load_json_output(cli(["list", "--json"])) == []


def test_import_missing_required_fields_fails_cleanly(cli, tmp_path):
    incomplete = tmp_path / "incomplete.json"
    incomplete.write_text(json.dumps({"id": "safe-id-0001", "target": "demo_user"}), encoding="utf-8")
    result = cli(["import", str(incomplete)])
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "missing:" in combined
    assert load_json_output(cli(["list", "--json"])) == []


@pytest.mark.parametrize("bad_id", UNSAFE_IDS)
def test_unsafe_case_id_is_rejected(cli, tmp_path, bad_id):
    payload = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    payload["id"] = bad_id
    case_file = tmp_path / "unsafe.json"
    case_file.write_text(json.dumps(payload), encoding="utf-8")
    result = cli(["import", str(case_file)])
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Nothing was imported" in combined
    assert load_json_output(cli(["list", "--json"])) == []


def test_delete_with_yes_removes_case(cli):
    assert cli(["import", str(SAMPLE_CASE)]).returncode == 0
    deleted = cli(["delete", SAMPLE_CASE_ID, "--yes"])
    assert deleted.returncode == 0, deleted.stdout + deleted.stderr
    assert load_json_output(cli(["list", "--json"])) == []
    missing = cli(["show", SAMPLE_CASE_ID, "--json"])
    assert missing.returncode != 0


def test_show_unknown_id_fails(cli):
    result = cli(["show", "missing-id"])
    assert result.returncode != 0
    assert "No investigation found" in (result.stdout + result.stderr)


def test_list_limit_and_offset(cli, ghost_home):
    assert cli(["import", str(SAMPLE_CASE)]).returncode == 0
    ingest = cli(
        [
            "ingest",
            str(Path(__file__).resolve().parents[1] / "fixtures" / "ingest" / "sherlock-demo_user.csv"),
            "--tool",
            "sherlock",
            "--authorized",
        ]
    )
    assert ingest.returncode == 0, ingest.stdout + ingest.stderr
    first = load_json_output(cli(["list", "--json", "--limit", "1", "--offset", "0"]))
    second = load_json_output(cli(["list", "--json", "--limit", "1", "--offset", "1"]))
    assert len(first) == 1
    assert len(second) == 1
    assert first[0]["id"] != second[0]["id"]


def test_existing_sqlite_database_loads_in_a_new_home(cli, ghost_home, tmp_path):
    assert cli(["import", str(SAMPLE_CASE)]).returncode == 0
    source_db = ghost_home / "data" / "ghost.db"
    assert source_db.is_file()

    new_home = tmp_path / "copied-home"
    (new_home / "data").mkdir(parents=True)
    shutil.copy2(source_db, new_home / "data" / "ghost.db")
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(source_db) + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, Path(str(new_home / "data" / "ghost.db") + suffix))

    listed = load_json_output(run_cli(["list", "--json"], home=new_home))
    assert len(listed) == 1
    assert listed[0]["id"] == SAMPLE_CASE_ID
    shown = load_json_output(run_cli(["show", SAMPLE_CASE_ID, "--json"], home=new_home))
    assert shown["target"] == "demo_user"
    assert shown["authorized_use"] is True


def test_ghost_home_isolation_does_not_touch_default_user_db(cli, ghost_home):
    db_path, before_mtime, before_size = user_data_marker()
    result = cli(["list", "--json"])
    assert result.returncode == 0, result.stderr
    assert (ghost_home / "data" / "ghost.db").is_file()
    doctor = cli(
        ["doctor", "--json"], extra_env={"GHOST_SECRET_KEY": None, "GHOST_API_TOKEN": None, "GHOST_HOST": None}
    )
    payload = load_json_output(doctor)
    data_path = next(item["detail"] for item in payload["checks"] if item["name"] == "data path")
    assert str(ghost_home / "data") in data_path
    assert "GHOST_HOME" in data_path
    if db_path.exists() and before_mtime is not None:
        stat = db_path.stat()
        assert stat.st_mtime == before_mtime
        assert stat.st_size == before_size
