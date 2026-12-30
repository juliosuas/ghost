"""Ingest public fixtures through the CLI. No network."""

from __future__ import annotations

import hashlib

import pytest

from tests.parity.conftest import INGEST_FIXTURES, INGEST_PROVENANCE_KEYS, load_json_output

FIXTURES = (
    ("sherlock-demo_user.csv", "sherlock", None, "demo_user", "username", 2),
    ("sherlock-demo_user.json", "sherlock", None, "demo_user", "username", 1),
    ("sherlock-demo_user.txt", "sherlock", "demo_user", "demo_user", "username", 2),
    ("sherlock-demo_user-console.txt", "sherlock", None, "demo_user", "username", 1),
    ("maigret-demo_user-simple.json", "maigret", None, "demo_user", "username", 1),
    ("maigret-demo_user.ndjson", "maigret", None, "demo_user", "username", 2),
    (
        "holehe_1710000000_demo_user@example.com_results.csv",
        "holehe",
        None,
        "demo_user@example.com",
        "email",
        2,
    ),
)


@pytest.mark.parametrize("filename,tool,case,target,input_type,records", FIXTURES)
def test_ingest_fixture_creates_readable_case(cli, filename, tool, case, target, input_type, records):
    source = INGEST_FIXTURES / filename
    args = ["ingest", str(source), "--tool", tool, "--authorized", "--scope", "authorized tool ingest"]
    if case:
        args.extend(["--case", case])
    result = cli(args)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Created case" in result.stdout
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert digest in result.stdout

    listed = load_json_output(cli(["list", "--json"]))
    assert len(listed) == 1
    assert listed[0]["target"] == target
    assert listed[0]["input_type"] == input_type
    assert listed[0]["authorized_use"] is True
    assert listed[0]["scope"] == "authorized tool ingest"

    shown = load_json_output(cli(["show", listed[0]["id"], "--json"]))
    ingest_records = shown["findings"]["ingest"]["records"]
    assert len(ingest_records) == records
    for record in ingest_records:
        assert set(record["provenance"]) == INGEST_PROVENANCE_KEYS
        assert record["provenance"]["tool"] == tool
        assert record["provenance"]["source_sha256"] == digest
        assert record["provenance"]["tool_version"] is None


def test_sherlock_txt_without_case_imports_nothing(cli):
    result = cli(["ingest", str(INGEST_FIXTURES / "sherlock-demo_user.txt"), "--tool", "sherlock"])
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "Nothing was imported" in combined
    assert load_json_output(cli(["list", "--json"])) == []


def test_ingest_csv_keeps_exact_claimed_url(cli):
    result = cli(
        [
            "ingest",
            str(INGEST_FIXTURES / "sherlock-demo_user.csv"),
            "--tool",
            "sherlock",
            "--authorized",
        ]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    case_id = load_json_output(cli(["list", "--json"]))[0]["id"]
    shown = load_json_output(cli(["show", case_id, "--json"]))
    claimed = next(record for record in shown["findings"]["ingest"]["records"] if record["status"] == "Claimed")
    exact = "https://example.com/demo_user/%2e%2e?x=1&y=2"
    assert claimed["url"] == exact
    assert claimed["provenance"]["url"] == exact
