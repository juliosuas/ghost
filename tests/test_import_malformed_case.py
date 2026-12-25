"""ghost import must reject malformed case files with a clean error, and keep valid round-trips."""

import copy
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from ghost.backend.db import get_investigation, init_db
from ghost.ui.cli import cli

SAMPLE_CASE = Path(__file__).resolve().parents[1] / "examples" / "sample-username-case.json"


@pytest.fixture(autouse=True)
def _setup_test_db(tmp_path, monkeypatch):
    """Point Ghost at a throwaway SQLite file for each test."""
    monkeypatch.setattr("ghost.backend.db.DB_PATH", tmp_path / "test_ghost.db")
    init_db()


def _without_row_ids(inv: dict) -> dict:
    """Drop SQLite row ids, which change when --replace reinserts entities."""
    inv = copy.deepcopy(inv)
    for entity in inv.get("entities", []):
        entity.pop("id", None)
    for rel in inv.get("relationships", []):
        for key in ("id", "source_entity_id", "target_entity_id"):
            rel.pop(key, None)
    return inv


def _sample() -> dict:
    return json.loads(SAMPLE_CASE.read_text(encoding="utf-8"))


def _write(tmp_path: Path, data, name: str = "case.json") -> Path:
    path = tmp_path / name
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _mutate(fn) -> dict:
    data = _sample()
    fn(data)
    return data


def _full_case() -> dict:
    """A sample case with every shape save_investigation reads populated."""
    data = _sample()
    data["findings"]["username"]["profiles"][0]["status"] = "found"
    data["findings"]["social"] = {
        "profiles": [
            {"platform": "Mastodon", "url": "https://mastodon.example.com/@demo_user", "username": "demo_user"}
        ]
    }
    data["findings"]["email"] = {
        "email": "demo_user@example.com",
        "breaches": {"breaches": [{"name": "ExampleBreach", "date": "2020-01-01"}]},
    }
    data["correlations"]["identities"] = [{"type": "email", "value": "demo_user@example.com", "confidence": 0.7}]
    data["correlations"]["locations"] = [{"value": "Example City", "lat": 1.0, "lon": 2.0, "source": "synthetic"}]
    return data


MALFORMED = [
    ("findings_list", lambda d: d.update(findings=[]), "findings must be an object"),
    ("findings_string", lambda d: d.update(findings="x"), "findings must be an object"),
    ("findings_module_string", lambda d: d["findings"].update(username="x"), "findings.username must be an object"),
    (
        "profiles_string",
        lambda d: d["findings"]["username"].update(profiles="x"),
        "findings.username.profiles must be a list of objects",
    ),
    (
        "profiles_list_of_strings",
        lambda d: d["findings"]["username"].update(profiles=["x"]),
        "findings.username.profiles must be a list of objects",
    ),
    (
        "social_profiles_list_of_ints",
        lambda d: d["findings"].update(social={"profiles": [1]}),
        "findings.social.profiles must be a list of objects",
    ),
    ("correlations_list", lambda d: d.update(correlations=[]), "correlations must be an object"),
    (
        "identities_string",
        lambda d: d["correlations"].update(identities="x"),
        "correlations.identities must be a list of objects",
    ),
    (
        "identities_list_of_strings",
        lambda d: d["correlations"].update(identities=["x"]),
        "correlations.identities must be a list of objects",
    ),
    (
        "locations_object",
        lambda d: d["correlations"].update(locations={"value": "x"}),
        "correlations.locations must be a list of objects",
    ),
    (
        "locations_list_of_ints",
        lambda d: d["correlations"].update(locations=[1]),
        "correlations.locations must be a list of objects",
    ),
    (
        "breaches_list",
        lambda d: d["findings"].update(email={"breaches": []}),
        "findings.email.breaches must be an object",
    ),
    (
        "breaches_inner_string",
        lambda d: d["findings"].update(email={"breaches": {"breaches": "x"}}),
        "findings.email.breaches.breaches must be a list of objects",
    ),
    (
        "breaches_list_of_strings",
        lambda d: d["findings"].update(email={"breaches": {"breaches": ["x"]}}),
        "findings.email.breaches.breaches must be a list of objects",
    ),
    ("target_list", lambda d: d.update(target=["demo_user"]), "target must be a string"),
    ("target_int", lambda d: d.update(target=5), "target must be a string"),
    ("missing_completed_at", lambda d: d.pop("completed_at"), "missing: completed_at"),
    ("completed_at_int", lambda d: d.update(completed_at=5), "completed_at must be a string or null"),
    ("risk_score_string", lambda d: d.update(risk_score="high"), "risk_score must be a number"),
    ("risk_score_bool", lambda d: d.update(risk_score=True), "risk_score must be a number"),
    ("id_list", lambda d: d.update(id=["x"]), "id must be a string"),
    ("status_object", lambda d: d.update(status={}), "status must be a string"),
    ("input_type_null", lambda d: d.update(input_type=None), "input_type must be a string"),
]


@pytest.mark.parametrize(("name", "mutate", "message"), MALFORMED, ids=[case[0] for case in MALFORMED])
def test_malformed_case_gives_clean_error_and_stores_nothing(tmp_path, name, mutate, message):
    case_file = _write(tmp_path, _mutate(mutate))

    result = CliRunner().invoke(cli, ["import", str(case_file)])

    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert "Traceback" not in result.output
    assert f"Invalid Ghost case file; {message}" in result.output
    assert get_investigation(_sample()["id"]) is None


def test_non_utf8_case_file_gives_clean_error(tmp_path):
    case_file = _write(tmp_path, b'{"id": "\xff\xfe", "target": "demo_user"}')

    result = CliRunner().invoke(cli, ["import", str(case_file)])

    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert "Traceback" not in result.output
    assert "Invalid JSON case file: not UTF-8 text" in result.output


@pytest.mark.parametrize("payload", [[], "case", 3, None], ids=["list", "string", "number", "null"])
def test_non_object_json_gives_clean_error(tmp_path, payload):
    case_file = _write(tmp_path, payload)

    result = CliRunner().invoke(cli, ["import", str(case_file)])

    assert result.exit_code == 1, result.output
    assert isinstance(result.exception, SystemExit), repr(result.exception)
    assert "expected a JSON object" in result.output


def test_invalid_json_still_gives_clean_error(tmp_path):
    case_file = _write(tmp_path, b"{not json")

    result = CliRunner().invoke(cli, ["import", str(case_file)])

    assert result.exit_code == 1, result.output
    assert "Invalid JSON case file" in result.output


def test_rejected_case_does_not_replace_existing_case(tmp_path):
    runner = CliRunner()
    good = _write(tmp_path, _sample(), "good.json")
    assert runner.invoke(cli, ["import", str(good)]).exit_code == 0

    bad = _mutate(lambda d: d.update(target="changed", findings=[]))
    bad_file = _write(tmp_path, bad, "bad.json")
    result = runner.invoke(cli, ["import", str(bad_file), "--replace"])

    assert result.exit_code == 1, result.output
    stored = get_investigation(_sample()["id"])
    assert stored["target"] == "demo_user"


def test_valid_sample_round_trip_export_import(tmp_path):
    runner = CliRunner()
    original = _sample()
    assert runner.invoke(cli, ["import", str(SAMPLE_CASE)]).exit_code == 0
    stored_first = copy.deepcopy(get_investigation(original["id"]))

    exported = tmp_path / "exported.json"
    export = runner.invoke(cli, ["export", original["id"], "--output", str(exported)])
    assert export.exit_code == 0, export.output

    again = runner.invoke(cli, ["import", str(exported), "--replace"])
    assert again.exit_code == 0, again.output
    assert _without_row_ids(get_investigation(original["id"])) == _without_row_ids(stored_first)

    reexported = tmp_path / "reexported.json"
    assert runner.invoke(cli, ["export", original["id"], "--output", str(reexported)]).exit_code == 0
    first = json.loads(exported.read_text(encoding="utf-8"))
    second = json.loads(reexported.read_text(encoding="utf-8"))
    assert _without_row_ids(second) == _without_row_ids(first)


def test_full_case_with_correlations_and_breaches_round_trips(tmp_path):
    runner = CliRunner()
    case = _full_case()
    case_file = _write(tmp_path, case)
    imported = runner.invoke(cli, ["import", str(case_file)])
    assert imported.exit_code == 0, imported.output

    exported = tmp_path / "full.json"
    assert runner.invoke(cli, ["export", case["id"], "--output", str(exported)]).exit_code == 0
    data = json.loads(exported.read_text(encoding="utf-8"))
    assert data["findings"]["email"]["breaches"]["breaches"] == case["findings"]["email"]["breaches"]["breaches"]
    # Correlations are not stored as a blob; import turns them into graph entities.
    entities = {(e["entity_type"], e["value"]) for e in data["entities"]}
    assert ("email", "demo_user@example.com") in entities
    assert ("location", "Example City") in entities
    assert ("breach", "ExampleBreach") in entities
    assert data["findings"]["social"]["profiles"] == case["findings"]["social"]["profiles"]

    again = runner.invoke(cli, ["import", str(exported), "--replace"])
    assert again.exit_code == 0, again.output


def test_completed_at_null_and_integer_id_are_accepted(tmp_path):
    runner = CliRunner()
    case = _mutate(lambda d: d.update(completed_at=None, id=42, status="running"))
    case_file = _write(tmp_path, case)

    result = runner.invoke(cli, ["import", str(case_file)])

    assert result.exit_code == 0, result.output
    stored = get_investigation("42")
    assert stored is not None
    assert stored["completed_at"] is None


def test_extra_keys_are_allowed(tmp_path):
    case = _mutate(lambda d: d.update(custom_note="kept"))
    case_file = _write(tmp_path, case)

    result = CliRunner().invoke(cli, ["import", str(case_file)])

    assert result.exit_code == 0, result.output
