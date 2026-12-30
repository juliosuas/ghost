"""Malformed case files must fail cleanly and write nothing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from ghost.backend.db import get_investigation, init_db, list_investigations
from ghost.ui.cli import cli

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sample-username-case.json"


@pytest.fixture(autouse=True)
def _setup_test_db(tmp_path, monkeypatch):
    monkeypatch.setattr("ghost.backend.db.DB_PATH", tmp_path / "ghost.db")
    init_db()


def _sample() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def _import_bytes(tmp_path: Path, payload: bytes):
    case_file = tmp_path / "case.json"
    case_file.write_bytes(payload)
    return CliRunner().invoke(cli, ["import", str(case_file)])


def test_valid_sample_still_imports():
    result = CliRunner().invoke(cli, ["import", str(SAMPLE)])
    assert result.exit_code == 0, result.output
    assert get_investigation("a1b2c3d4-e5f6-4789-8abc-def012345678") is not None


def test_non_utf8_file_is_rejected(tmp_path):
    result = _import_bytes(tmp_path, b"\xff\xfe not utf-8")
    assert result.exit_code != 0
    assert "not UTF-8" in result.output
    assert "Traceback" not in result.output
    assert list_investigations() == []


def test_json_array_is_rejected(tmp_path):
    result = _import_bytes(tmp_path, b"[]")
    assert result.exit_code != 0
    assert "Nothing was imported" in result.output
    assert "Traceback" not in result.output
    assert list_investigations() == []


@pytest.mark.parametrize(
    "mutator, needle",
    [
        (lambda case: case.pop("completed_at"), "completed_at"),
        (lambda case: case.__setitem__("target", 12), "target must be a string"),
        (lambda case: case.__setitem__("findings", []), "findings must be an object"),
        (lambda case: case.__setitem__("findings", None), "findings must be an object"),
        (lambda case: case.__setitem__("correlations", None), "correlations must be an object"),
        (lambda case: case.__setitem__("authorized_use", "false"), "authorized_use must be a boolean"),
        (lambda case: case.__setitem__("risk_score", "high"), "risk_score must be a number"),
        (
            lambda case: case["findings"].__setitem__("username", {"profiles": ["nope"]}),
            "profiles must be a list of objects",
        ),
    ],
)
def test_wrong_shapes_are_rejected(tmp_path, mutator, needle):
    case = _sample()
    mutator(case)
    result = _import_bytes(tmp_path, json.dumps(case).encode("utf-8"))
    assert result.exit_code != 0
    assert needle in result.output
    assert "Nothing was imported" in result.output
    assert "Traceback" not in result.output
    assert list_investigations() == []
