"""Investigate through the CLI with AI off and HTTP mocked at the process boundary."""

from __future__ import annotations

import json

from tests.parity.conftest import REPORT_PROVENANCE_KEYS, load_json_output, run_cli


def test_investigate_no_ai_writes_json_report_with_provenance(cli, ghost_home, tmp_path):
    report_path = tmp_path / "demo-report.json"
    result = cli(
        [
            "investigate",
            "demo_user",
            "--type",
            "username",
            "--modules",
            "username",
            "--no-ai",
            "--authorized",
            "--scope",
            "authorized self-audit demo",
            "--format",
            "json",
            "--output",
            str(report_path),
        ],
        offline=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["target"] == "demo_user"
    assert report["input_type"] == "username"
    assert report["status"] == "completed"
    assert report["authorized_use"] is True
    assert report["scope"] == "authorized self-audit demo"
    provenance = report["provenance"]
    assert set(provenance) == REPORT_PROVENANCE_KEYS
    assert provenance["target"] == "demo_user"
    assert provenance["input_type"] == "username"
    assert provenance["investigation_id"] == report["id"]
    assert provenance["scope"] == "authorized self-audit demo"
    assert provenance["authorized_use"] is True
    assert provenance["modules_run"] == ["username"]
    assert provenance["module_count"] == 1
    assert isinstance(provenance["source_urls"], list)
    assert provenance["source_url_count"] == len(provenance["source_urls"])
    assert report["findings"]["username"]["username"] == "demo_user"
    assert report["findings"]["username"]["platforms_checked"] == 70

    # Current CLI writes the report file; SQLite is filled by a later import.
    assert load_json_output(cli(["list", "--json"])) == []
    imported = cli(["import", str(report_path)])
    assert imported.returncode == 0, imported.stdout + imported.stderr
    stored = load_json_output(cli(["show", report["id"], "--json"]))
    assert stored["target"] == "demo_user"
    assert stored["authorized_use"] is True
    assert stored["scope"] == "authorized self-audit demo"


def test_investigate_without_authorized_records_the_flag_as_false(ghost_home, tmp_path):
    report_path = tmp_path / "unauth-report.json"
    result = run_cli(
        [
            "investigate",
            "demo_user",
            "--type",
            "username",
            "--modules",
            "username",
            "--no-ai",
            "--format",
            "json",
            "--output",
            str(report_path),
        ],
        home=ghost_home,
        offline=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["authorized_use"] is False
    assert report["scope"] == "authorized CLI investigation"
    assert report["provenance"]["authorized_use"] is False
