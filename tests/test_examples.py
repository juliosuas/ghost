"""Keep example artifacts valid so docs stay honest."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from ghost.cli import cli
from ghost.paths import prepare_storage
from ghost.report import Reporter
from tests.support import store_for

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SAMPLE_CASE = EXAMPLES / "sample-username-case.json"


@pytest.fixture(autouse=True)
def _setup_test_home(tmp_path, monkeypatch):
    """Point Ghost at a throwaway home for each test."""
    home = tmp_path / "home"
    monkeypatch.setenv("GHOST_HOME", str(home))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return home


def test_sample_username_case_is_importable(tmp_path):
    """The shipped username sample must import as a Ghost case file."""
    data = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    required = {"id", "target", "input_type", "status", "started_at"}
    assert required <= set(data)
    assert data["target"] == "demo_user"
    assert data["authorized_use"] is True
    assert "@" not in data["target"]

    result = CliRunner().invoke(cli, ["import", str(SAMPLE_CASE)])
    assert result.exit_code == 0, result.output

    loaded = store_for(tmp_path / "home").get(data["id"])
    assert loaded is not None
    public = loaded.to_dict()
    assert public["scope"] == "authorized self-audit demo"
    assert public["findings"]["username"]["platforms_checked"] == 70
    assert public["findings"]["username"]["found_count"] == 3


def test_sample_case_report_provenance(tmp_path):
    """Report provenance should list the sample's placeholder source URLs."""
    data = json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))
    output = tmp_path / "report.json"
    layout = prepare_storage({"GHOST_HOME": str(tmp_path / "home")})
    Reporter(layout).generate(data, "json", output)

    report = json.loads(output.read_text(encoding="utf-8"))
    provenance = report["provenance"]
    assert provenance["authorized_use"] is True
    assert provenance["scope"] == "authorized self-audit demo"
    assert provenance["modules_run"] == ["username"]
    assert provenance["source_url_count"] == 3
    assert "https://github.example.com/demo_user" in provenance["source_urls"]
    assert all(".example.com" in url for url in provenance["source_urls"])
