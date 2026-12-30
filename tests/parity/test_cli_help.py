"""CLI help text is part of the public command contract."""

from __future__ import annotations

from tests.parity.conftest import run_cli

COMMANDS = (
    "delete",
    "doctor",
    "export",
    "import",
    "ingest",
    "interactive",
    "investigate",
    "list",
    "show",
)

INVESTIGATE_FLAGS = (
    "--type",
    "--modules",
    "--output",
    "--format",
    "--no-ai",
    "--scope",
    "--authorized",
)


def test_root_help_lists_public_commands(ghost_home):
    result = run_cli(["--help"], home=ghost_home)
    assert result.returncode == 0, result.stderr
    for command in COMMANDS:
        assert command in result.stdout
    for flag in INVESTIGATE_FLAGS:
        assert flag in result.stdout


def test_investigate_help_lists_flags(ghost_home):
    result = run_cli(["investigate", "--help"], home=ghost_home)
    assert result.returncode == 0, result.stderr
    for flag in INVESTIGATE_FLAGS:
        assert flag in result.stdout
    assert "TARGET" in result.stdout


def test_case_command_help_lists_public_options(ghost_home):
    expected = {
        "list": ("--limit", "--offset", "--json"),
        "show": ("--json", "INVESTIGATION_ID"),
        "export": ("--output", "INVESTIGATION_ID"),
        "import": ("--replace", "CASE_FILE"),
        "delete": ("--yes", "INVESTIGATION_ID"),
        "ingest": ("--tool", "--case", "--scope", "--authorized", "FILE"),
        "doctor": ("--json", "GHOST_SECRET_KEY", "GHOST_HOST", "GHOST_API_TOKEN"),
        "interactive": (),
    }
    for command, needles in expected.items():
        result = run_cli([command, "--help"], home=ghost_home)
        assert result.returncode == 0, f"{command}: {result.stderr}"
        for needle in needles:
            assert needle in result.stdout, f"{command} help missing {needle}"
