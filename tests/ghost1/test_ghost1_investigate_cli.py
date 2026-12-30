"""CLI investigate, doctor, and interactive entrypoints with offline collectors."""

from __future__ import annotations

import json

from ghost.domain import REPORT_PROVENANCE_KEYS
from tests.ghost1.conftest import load_json_output, run_ghost


def test_investigate_json_writes_report_and_does_not_insert_sqlite(ghost_home, tmp_path):
    report_path = tmp_path / "ghost1-report.json"
    result = run_ghost(
        [
            "investigate",
            "demo_user",
            "--type",
            "username",
            "--modules",
            "username",
            "--no-ai",
            "--authorized",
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
    assert report["target"] == "demo_user"
    assert report["input_type"] == "username"
    assert report["status"] == "completed"
    assert report["authorized_use"] is True
    assert set(report["provenance"]) == set(REPORT_PROVENANCE_KEYS)
    assert report["provenance"]["modules_run"] == ["username"]
    assert report["findings"]["username"]["username"] == "demo_user"
    assert report["findings"]["username"]["platforms_checked"] == 70
    assert load_json_output(run_ghost(["list", "--json"], home=ghost_home)) == []


def test_investigate_without_authorized_records_false(ghost_home, tmp_path):
    report_path = tmp_path / "unauth.json"
    result = run_ghost(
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


def test_unknown_modules_complete_with_empty_findings(ghost_home, tmp_path):
    report_path = tmp_path / "nosuch.json"
    result = run_ghost(
        [
            "investigate",
            "demo_user",
            "--modules",
            "nosuch",
            "--no-ai",
            "--format",
            "json",
            "--output",
            str(report_path),
        ],
        home=ghost_home,
        offline=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["findings"] == {}
    assert report["status"] == "completed"


def test_default_username_run_does_not_include_experimental_modules(ghost_home, tmp_path):
    report_path = tmp_path / "default.json"
    result = run_ghost(
        [
            "investigate",
            "demo_user",
            "--type",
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
    assert set(report["findings"]) == {"username"}
    assert "social" not in report["findings"]
    assert "darkweb" not in report["findings"]


def test_modules_social_runs_experimental_collector(ghost_home, tmp_path):
    report_path = tmp_path / "social.json"
    result = run_ghost(
        [
            "investigate",
            "demo_user",
            "--modules",
            "social",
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
    assert set(report["findings"]) == {"social"}


def test_default_report_path_is_under_investigations(ghost_home):
    result = run_ghost(
        ["investigate", "demo_user", "--type", "username", "--modules", "username", "--no-ai", "--format", "json"],
        home=ghost_home,
        offline=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    reports = list((ghost_home / "investigations").glob("*/report.json"))
    assert len(reports) == 1
    payload = json.loads(reports[0].read_text(encoding="utf-8"))
    assert payload["target"] == "demo_user"
    assert load_json_output(run_ghost(["list", "--json"], home=ghost_home)) == []


def test_doctor_json_fails_closed_without_secret_and_token(ghost_home):
    result = run_ghost(
        ["doctor", "--json"],
        home=ghost_home,
        extra_env={"GHOST_SECRET_KEY": None, "GHOST_API_TOKEN": None, "GHOST_HOST": None},
    )
    assert result.returncode == 1
    payload = load_json_output(result)
    assert payload["ok"] is False
    assert payload["error_count"] >= 2
    by_name = {item["name"]: item for item in payload["checks"]}
    assert by_name["GHOST_SECRET_KEY"]["ok"] is False
    assert by_name["GHOST_API_TOKEN"]["ok"] is False
    assert by_name["GHOST_HOST"]["ok"] is True


def test_doctor_json_passes_with_loopback_secret_and_token(ghost_home):
    result = run_ghost(
        ["doctor", "--json"],
        home=ghost_home,
        extra_env={
            "GHOST_SECRET_KEY": "parity-test-secret-not-a-default",
            "GHOST_API_TOKEN": "parity-test-api-token",
            "GHOST_HOST": "127.0.0.1",
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = load_json_output(result)
    assert payload["ok"] is True
    assert payload["error_count"] == 0


def test_interactive_asks_report_format_and_confirms(monkeypatch):
    from ghost import cli as cli_mod

    prompts: list[tuple[str, dict]] = []
    executed: list[dict] = []
    answers = iter(["1", "demo_user", "json", "0"])

    def fake_prompt(message, **kwargs):
        prompts.append((str(message), kwargs))
        return next(answers)

    confirms: list[str] = []

    def fake_confirm(message, **kwargs):
        confirms.append(str(message))
        assert kwargs.get("default") is True
        return True

    monkeypatch.setattr(cli_mod.Prompt, "ask", fake_prompt)
    monkeypatch.setattr(cli_mod.Confirm, "ask", fake_confirm)
    monkeypatch.setattr(cli_mod, "_execute_investigation", lambda **kwargs: executed.append(kwargs))
    monkeypatch.setattr(cli_mod, "_print_banner", lambda: None)

    cli_mod._interactive_loop()

    format_prompts = [kwargs for message, kwargs in prompts if "Report format" in message]
    assert format_prompts
    assert format_prompts[0].get("choices") == ["html", "pdf", "json", "markdown"]
    assert format_prompts[0].get("default") == "html"
    assert confirms == ["Start investigation on demo_user?"]
    assert executed == [
        {
            "target": "demo_user",
            "input_type": "username",
            "modules": None,
            "output": None,
            "report_format": "json",
            "no_ai": False,
            "scope": cli_mod.DEFAULT_SCOPE,
            "authorized": False,
        }
    ]


def test_interactive_non_tty_aborts_after_menu(ghost_home):
    result = run_ghost(["interactive"], home=ghost_home, stdin="")
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "INVESTIGATION MENU" in combined or "Username Investigation" in combined


def test_no_command_non_tty_prints_menu(ghost_home):
    result = run_ghost([], home=ghost_home, stdin="")
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Username Investigation" in combined
