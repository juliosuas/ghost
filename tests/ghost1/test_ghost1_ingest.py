"""Ghost 1.0 local ingest of Sherlock, Maigret, and Holehe reports."""

from __future__ import annotations

import ast
import csv
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import pytest

from ghost1.ingest import MAX_INGEST_BYTES, IngestError, ingest_file
from ghost1.store import Store
from tests.ghost1.conftest import load_json_output, run_ghost1

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ingest"
FROZEN = datetime(2026, 10, 9, 8, 33, tzinfo=timezone.utc)
EXACT_URL = "https://example.com/demo_user/%2e%2e?x=1&y=2"
PROVENANCE_KEYS = {"tool", "tool_version", "ingested_at", "source_sha256", "url"}

FIXTURE_CASES = (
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


def _store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "data" / "ghost.db")
    store.init()
    return store


def _ingest(store: Store, name: str, tool: str, **kwargs):
    return ingest_file(FIXTURES / name, tool, store, ingested_at=FROZEN, **kwargs)


def _records(investigation: dict) -> list[dict]:
    return investigation["findings"]["ingest"]["records"]


@pytest.mark.parametrize("filename,tool,case,target,input_type,records", FIXTURE_CASES)
def test_cli_ingest_fixture_creates_readable_case(ghost_home, filename, tool, case, target, input_type, records):
    source = FIXTURES / filename
    args = ["ingest", str(source), "--tool", tool, "--authorized", "--scope", "authorized tool ingest"]
    if case:
        args.extend(["--case", case])
    result = run_ghost1(args, home=ghost_home)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Created case" in result.stdout
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert digest in result.stdout

    listed = load_json_output(run_ghost1(["list", "--json"], home=ghost_home))
    assert len(listed) == 1
    assert listed[0]["target"] == target
    assert listed[0]["input_type"] == input_type
    assert listed[0]["authorized_use"] is True
    assert listed[0]["scope"] == "authorized tool ingest"

    shown = load_json_output(run_ghost1(["show", listed[0]["id"], "--json"], home=ghost_home))
    ingest_records = shown["findings"]["ingest"]["records"]
    assert len(ingest_records) == records
    for record in ingest_records:
        assert set(record["provenance"]) == PROVENANCE_KEYS
        assert record["provenance"]["tool"] == tool
        assert record["provenance"]["source_sha256"] == digest
        assert record["provenance"]["tool_version"] is None


def test_cli_sherlock_txt_without_case_imports_nothing(ghost_home):
    result = run_ghost1(
        ["ingest", str(FIXTURES / "sherlock-demo_user.txt"), "--tool", "sherlock"],
        home=ghost_home,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert combined.rstrip().endswith("Nothing was imported.")
    assert load_json_output(run_ghost1(["list", "--json"], home=ghost_home)) == []


def test_cli_csv_keeps_exact_claimed_url(ghost_home):
    result = run_ghost1(
        ["ingest", str(FIXTURES / "sherlock-demo_user.csv"), "--tool", "sherlock", "--authorized"],
        home=ghost_home,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    case_id = load_json_output(run_ghost1(["list", "--json"], home=ghost_home))[0]["id"]
    shown = load_json_output(run_ghost1(["show", case_id, "--json"], home=ghost_home))
    claimed = next(record for record in shown["findings"]["ingest"]["records"] if record["status"] == "Claimed")
    assert claimed["url"] == EXACT_URL
    assert claimed["provenance"]["url"] == EXACT_URL


def test_cli_second_ingest_appends_records(ghost_home):
    first = run_ghost1(
        ["ingest", str(FIXTURES / "sherlock-demo_user.csv"), "--tool", "sherlock"],
        home=ghost_home,
    )
    assert first.returncode == 0, first.stdout + first.stderr
    case_id = load_json_output(run_ghost1(["list", "--json"], home=ghost_home))[0]["id"]
    second = run_ghost1(
        [
            "ingest",
            str(FIXTURES / "maigret-demo_user-simple.json"),
            "--tool",
            "maigret",
            "--case",
            case_id,
        ],
        home=ghost_home,
    )
    assert second.returncode == 0, second.stdout + second.stderr
    assert "Updated case" in second.stdout
    shown = load_json_output(run_ghost1(["show", case_id, "--json"], home=ghost_home))
    assert len(shown["findings"]["ingest"]["records"]) == 3


def test_sherlock_csv_fields_and_provenance(tmp_path):
    store = _store(tmp_path)
    result = _ingest(store, "sherlock-demo_user.csv", "sherlock", authorized_use=True)
    investigation = result.investigation
    assert result.created is True
    assert investigation["target"] == "demo_user"
    records = _records(investigation)
    claimed = records[0]
    assert claimed["url"] == EXACT_URL
    assert claimed["fields"]["response_time_s"] == "0.4200"
    assert claimed["fields"]["http_status"] == "200"
    assert tuple(claimed["provenance"]) == tuple(PROVENANCE_KEYS) or set(claimed["provenance"]) == PROVENANCE_KEYS
    assert claimed["provenance"]["ingested_at"] == FROZEN.isoformat()
    digest = hashlib.sha256((FIXTURES / "sherlock-demo_user.csv").read_bytes()).hexdigest()
    assert claimed["provenance"]["source_sha256"] == digest == result.source_sha256
    profiles = [entity for entity in investigation["entities"] if entity["entity_type"] == "profile"]
    assert [entity["value"] for entity in profiles] == [EXACT_URL]


def test_sherlock_txt_requires_case(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(IngestError, match="no subject"):
        _ingest(store, "sherlock-demo_user.txt", "sherlock")
    assert store.list() == []
    result = _ingest(store, "sherlock-demo_user.txt", "sherlock", case="demo_user")
    assert [record["url"] for record in _records(result.investigation)] == [
        "https://example.com/demo_user",
        "https://example.com/other/demo_user",
    ]


def test_sherlock_console_and_json(tmp_path):
    store = _store(tmp_path)
    console = _ingest(store, "sherlock-demo_user-console.txt", "sherlock")
    record = _records(console.investigation)[0]
    assert record["platform"] == "Example"
    assert record["url"] == "https://example.com/demo_user"
    json_store = _store(tmp_path / "json")
    parsed = _ingest(json_store, "sherlock-demo_user.json", "sherlock")
    assert _records(parsed.investigation)[0]["fields"]["http_status"] == 200


def test_sherlock_json_rejects_site_manifest(tmp_path):
    store = _store(tmp_path)
    manifest = tmp_path / "sites.json"
    manifest.write_text(
        '{"Example": {"urlMain": "https://example.com", "errorType": "status_code"}}',
        encoding="utf-8",
    )
    with pytest.raises(IngestError, match="site manifest"):
        ingest_file(manifest, "sherlock", store, ingested_at=FROZEN)
    assert store.list() == []


def test_maigret_simple_and_ndjson(tmp_path):
    store = _store(tmp_path)
    simple = _ingest(store, "maigret-demo_user-simple.json", "maigret")
    record = _records(simple.investigation)[0]
    assert record["source_format"] == "simple"
    assert record["fields"]["ids"]["bio"] == "demo_user synthetic fixture"
    ndjson_store = _store(tmp_path / "ndjson")
    ndjson = _ingest(ndjson_store, "maigret-demo_user.ndjson", "maigret")
    assert [item["url"] for item in _records(ndjson.investigation)] == [
        "https://example.com/demo_user",
        "https://example.org/demo_user",
    ]


def test_maigret_json_array_fails(tmp_path):
    store = _store(tmp_path)
    path = tmp_path / "array.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(IngestError, match="not an array"):
        ingest_file(path, "maigret", store, ingested_at=FROZEN)
    assert store.list() == []


def test_holehe_filename_and_raw_others(tmp_path):
    store = _store(tmp_path)
    result = _ingest(store, "holehe_1710000000_demo_user@example.com_results.csv", "holehe")
    investigation = result.investigation
    assert investigation["target"] == "demo_user@example.com"
    assert investigation["input_type"] == "email"
    records = _records(investigation)
    assert records[0]["status"] == "Claimed"
    assert records[0]["url"] is None
    assert records[0]["provenance"]["url"] is None
    assert records[0]["fields"]["others"] == "{'FullName': 'Demo'}"
    assert records[1]["status"] == "Available"
    accounts = [entity for entity in investigation["entities"] if entity["entity_type"] == "account"]
    assert [entity["value"] for entity in accounts] == ["example.com"]


def test_holehe_renamed_file_needs_case(tmp_path):
    store = _store(tmp_path)
    source = FIXTURES / "holehe_1710000000_demo_user@example.com_results.csv"
    path = tmp_path / "renamed.csv"
    path.write_bytes(source.read_bytes())
    with pytest.raises(IngestError, match="no subject"):
        ingest_file(path, "holehe", store, ingested_at=FROZEN)
    assert store.list() == []
    result = ingest_file(path, "holehe", store, case="demo_user@example.com", ingested_at=FROZEN)
    assert result.investigation["target"] == "demo_user@example.com"


def test_second_ingest_appends_and_keeps_summary(tmp_path):
    store = _store(tmp_path)
    first = _ingest(store, "sherlock-demo_user.csv", "sherlock")
    payload = first.investigation
    payload["findings"]["username"] = {
        "profiles": [{"platform": "Example", "url": "https://example.com/kept", "status": "found"}]
    }
    payload["summary"] = "keep this summary"
    store.save_case(
        {
            "id": payload["id"],
            "target": payload["target"],
            "input_type": payload["input_type"],
            "scope": payload["scope"],
            "authorized_use": False,
            "status": "completed",
            "started_at": payload["started_at"],
            "completed_at": payload["completed_at"],
            "summary": "keep this summary",
            "risk_score": 0.2,
            "errors": [],
            "findings": payload["findings"],
        }
    )
    second = _ingest(store, "maigret-demo_user-simple.json", "maigret", case="demo_user")
    assert second.created is False
    assert second.investigation["id"] == first.investigation["id"]
    assert second.investigation["summary"] == "keep this summary"
    assert second.investigation["findings"]["username"]["profiles"][0]["url"] == "https://example.com/kept"
    assert len(_records(second.investigation)) == 3


def test_ambiguous_case_name_writes_nothing(tmp_path):
    store = _store(tmp_path)
    _ingest(store, "sherlock-demo_user.csv", "sherlock")
    _ingest(store, "sherlock-demo_user.csv", "sherlock")
    with pytest.raises(IngestError, match="ambiguous|matches"):
        _ingest(store, "maigret-demo_user-simple.json", "maigret", case="demo_user")
    assert len(store.list()) == 2
    for summary in store.list():
        stored = store.get(summary.id)
        assert stored is not None
        assert len(_records(stored.to_dict())) == 2


def test_empty_file_and_non_utf8_fail(tmp_path):
    store = _store(tmp_path)
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    with pytest.raises(IngestError, match="empty"):
        ingest_file(empty, "sherlock", store, ingested_at=FROZEN)
    bad = tmp_path / "latin.csv"
    bad.write_bytes(b"\xff\xfe username")
    with pytest.raises(IngestError, match="UTF-8"):
        ingest_file(bad, "sherlock", store, ingested_at=FROZEN)
    assert store.list() == []


def test_whitespace_case_fails(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(IngestError, match="non-empty id or name"):
        _ingest(store, "sherlock-demo_user.csv", "sherlock", case=" demo_user")
    assert store.list() == []


def test_size_cap_stat_before_read(tmp_path, monkeypatch):
    store = _store(tmp_path)
    assert MAX_INGEST_BYTES == 50 * 1024 * 1024
    monkeypatch.setattr("ghost1.ingest.MAX_INGEST_BYTES", 10)
    path = tmp_path / "big.csv"
    path.write_bytes(b"x" * 11)
    calls = {"open": 0}
    real_open = Path.open

    def wrapped(self, *args, **kwargs):
        if self == path:
            calls["open"] += 1
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", wrapped)
    with pytest.raises(IngestError, match="Refusing to read"):
        ingest_file(path, "sherlock", store, ingested_at=FROZEN)
    assert calls["open"] == 0
    assert store.list() == []


def test_bounded_read_rejects_growth(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr("ghost1.ingest.MAX_INGEST_BYTES", 10)
    path = tmp_path / "grows.csv"
    path.write_bytes(b"x" * 11)
    real_stat = Path.stat

    class _SmallStat:
        def __init__(self, real):
            self.st_mode = real.st_mode
            self.st_size = 1

    def small_stat(self, *args, **kwargs):
        result = real_stat(self, *args, **kwargs)
        if self == path:
            return _SmallStat(result)
        return result

    monkeypatch.setattr(Path, "stat", small_stat)
    with pytest.raises(IngestError, match="grew past"):
        ingest_file(path, "sherlock", store, ingested_at=FROZEN)
    assert store.list() == []


def test_deeply_nested_json_is_an_ingest_error(tmp_path):
    store = _store(tmp_path)
    nested = "[" * 10000 + "]" * 10000
    sherlock = tmp_path / "nested.json"
    sherlock.write_text(nested, encoding="utf-8")
    with pytest.raises(IngestError, match="sherlock JSON: nesting exceeds"):
        ingest_file(sherlock, "sherlock", store, ingested_at=FROZEN)
    maigret = tmp_path / "nested-simple.json"
    maigret.write_text(nested, encoding="utf-8")
    with pytest.raises(IngestError, match="maigret JSON: nesting exceeds"):
        ingest_file(maigret, "maigret", store, ingested_at=FROZEN)
    assert store.list() == []


def test_csv_field_over_the_reader_limit_is_an_ingest_error(tmp_path):
    store = _store(tmp_path)
    wide = "a" * (csv.field_size_limit() + 1)
    sherlock = tmp_path / "wide.csv"
    sherlock.write_text(
        "username,name,url_main,url_user,exists,http_status,response_time_s\n"
        f"demo_user,Example,https://example.com/,https://example.com/{wide},Claimed,200,0.1\n",
        encoding="utf-8",
    )
    with pytest.raises(IngestError, match="sherlock CSV: field larger than field limit"):
        ingest_file(sherlock, "sherlock", store, ingested_at=FROZEN)
    holehe = tmp_path / "wide-holehe.csv"
    holehe.write_text(
        "name,domain,method,frequent_rate_limit,rateLimit,exists,emailrecovery,phoneNumber,others\n"
        f"Example,example.com,register,False,False,True,,,{wide}\n",
        encoding="utf-8",
    )
    with pytest.raises(IngestError, match="holehe CSV: field larger than field limit"):
        ingest_file(holehe, "holehe", store, case="demo_user@example.com", ingested_at=FROZEN)
    assert store.list() == []


def test_parser_does_not_import_network_or_process_modules():
    import ghost1.ingest as ingest_module

    tree = ast.parse(Path(ingest_module.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint({"subprocess", "requests", "aiohttp", "urllib", "socket", "http"})


def test_cli_failure_text_ends_with_nothing_imported(ghost_home, tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("username,url\ndemo_user,https://example.com/demo_user\n", encoding="utf-8")
    result = run_ghost1(["ingest", str(bad), "--tool", "sherlock"], home=ghost_home)
    combined = (result.stdout + result.stderr).rstrip()
    assert result.returncode != 0
    assert combined.endswith("Nothing was imported.")
    assert "Traceback" not in combined
    assert load_json_output(run_ghost1(["list", "--json"], home=ghost_home)) == []
