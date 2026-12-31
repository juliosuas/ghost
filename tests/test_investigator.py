"""Tests for Ghost investigation engine, store, CLI, and API."""

import json

import pytest
from click.testing import CliRunner

from ghost.api import create_app
from ghost.cli import cli
from ghost.config import parse_config
from ghost.doctor import has_error, run_doctor_checks, summarize_doctor_checks
from ghost.domain import DEFAULT_MODULES_BY_TYPE, InvestigationRequest, detect_input_type
from ghost.investigate import investigate
from ghost.paths import resolve_database_path
from ghost.report import Reporter
from ghost.runtime import build_runtime
from tests.ghost1.fakes import FakeCollector, registry_for
from tests.support import case_payload, store_for

_TEST_API_TOKEN = "test-api-token-not-for-production"
_TEST_SECRET = "test-secret-not-a-default"


class TestInputDetection:
    def test_email(self):
        assert detect_input_type("user@example.com") == "email"

    def test_phone_plus(self):
        assert detect_input_type("+15551234567") == "phone"

    def test_phone_digits(self):
        assert detect_input_type("555-123-4567") == "phone"

    def test_domain(self):
        assert detect_input_type("example.com") == "domain"

    def test_domain_subdomain(self):
        assert detect_input_type("sub.example.co.uk") == "domain"

    def test_name(self):
        assert detect_input_type("John Doe") == "name"

    def test_username(self):
        assert detect_input_type("johndoe") == "username"


class TestCasePayload:
    def test_create(self):
        payload = case_payload(id="a" * 36, target="johndoe", status="pending", risk_score=0.0)
        assert payload["target"] == "johndoe"
        assert payload["input_type"] == "username"
        assert payload["status"] == "pending"
        assert payload["risk_score"] == 0.0
        assert isinstance(payload["id"], str) and len(payload["id"]) == 36

    def test_to_dict_serializable(self):
        payload = case_payload(
            target="test@example.com",
            input_type="email",
            scope="self-audit",
            authorized_use=True,
            findings={"username": {"profiles": [{"platform": "GitHub", "url": "https://github.com/target"}]}},
        )
        json.dumps(payload)


class TestModuleRouting:
    def test_username_modules(self):
        assert DEFAULT_MODULES_BY_TYPE["username"] == ("username",)
        assert "social" not in DEFAULT_MODULES_BY_TYPE["username"]
        assert "darkweb" not in DEFAULT_MODULES_BY_TYPE["username"]

    def test_email_modules(self):
        assert "email" in DEFAULT_MODULES_BY_TYPE["email"]
        assert "username" in DEFAULT_MODULES_BY_TYPE["email"]
        assert "social" not in DEFAULT_MODULES_BY_TYPE["email"]
        assert "darkweb" not in DEFAULT_MODULES_BY_TYPE["email"]

    def test_phone_modules(self):
        assert DEFAULT_MODULES_BY_TYPE["phone"] == ("phone",)
        assert "social" not in DEFAULT_MODULES_BY_TYPE["phone"]

    def test_domain_modules(self):
        assert "domain" in DEFAULT_MODULES_BY_TYPE["domain"]
        assert "geolocation" in DEFAULT_MODULES_BY_TYPE["domain"]


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("GHOST_HOME", str(home))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return store_for(home)


class TestDatabase:
    def test_save_and_retrieve(self, store):
        payload = case_payload(
            id="save-case",
            target="johndoe",
            status="completed",
            risk_score=0.65,
            summary="Test summary",
            authorized_use=False,
            findings={
                "username": {
                    "username": "johndoe",
                    "profiles": [
                        {"platform": "GitHub", "url": "https://github.com/johndoe", "status": "found"},
                        {"platform": "Twitter", "url": "https://x.com/johndoe", "status": "found"},
                    ],
                    "found_count": 2,
                }
            },
        )
        store.save_case(payload)

        loaded = store.get("save-case")
        assert loaded is not None
        public = loaded.to_dict()
        assert public["target"] == "johndoe"
        assert public["authorized_use"] is False
        assert public["status"] == "completed"
        assert public["risk_score"] == 0.65
        assert "username" in public["findings"]
        assert public["findings"]["username"]["found_count"] == 2

    def test_list_investigations(self, store):
        for index in range(3):
            store.save_case(
                case_payload(
                    id=f"list-{index}",
                    target=f"target{index}",
                    scope="client-owned audit",
                    authorized_use=True,
                    started_at=f"2026-01-0{index + 1}T00:00:00+00:00",
                )
            )
        results = store.list()
        assert len(results) == 3
        assert results[0].scope == "client-owned audit"
        assert results[0].authorized_use is True

    def test_get_nonexistent(self, store):
        assert store.get("nonexistent-id") is None

    def test_delete(self, store):
        store.save_case(case_payload(id="todelete", target="todelete"))
        assert store.delete("todelete") is True
        assert store.get("todelete") is None

    def test_delete_nonexistent(self, store):
        assert store.delete("nope") is False

    def test_graph_data(self, store):
        store.save_case(
            case_payload(
                id="graphtest",
                target="graphtest",
                findings={
                    "username": {
                        "profiles": [
                            {"platform": "GitHub", "url": "https://github.com/graphtest", "status": "found"},
                        ]
                    }
                },
            )
        )
        graph = store.graph("graphtest")
        assert graph is not None
        payload = graph.to_dict()
        assert "nodes" in payload
        assert "links" in payload
        assert len(payload["nodes"]) >= 1

    def test_graph_nonexistent(self, store):
        assert store.graph("nope") is None

    def test_entities_stored(self, store):
        store.save_case(
            case_payload(
                id="entitytest",
                target="entitytest",
                input_type="email",
                findings={
                    "email": {
                        "email": "test@example.com",
                        "breaches": {
                            "breaches": [
                                {"name": "TestBreach", "date": "2023-01-01"},
                            ]
                        },
                    }
                },
            )
        )

        loaded = store.get("entitytest")
        assert loaded is not None
        public = loaded.to_dict()
        assert len(public["entities"]) > 0
        types = {entity["entity_type"] for entity in public["entities"]}
        assert "target" in types


class TestDatabaseConfiguration:
    def test_sqlite_database_url_resolves_absolute_path(self, tmp_path):
        db_path = tmp_path / "ghost-v2.db"
        assert resolve_database_path(f"sqlite:///{db_path}", data_dir=tmp_path / "data") == db_path

    def test_plain_relative_database_path_resolves_under_data_dir(self, tmp_path):
        data_dir = tmp_path / "data"
        assert resolve_database_path("ghost-local.db", data_dir=data_dir) == data_dir / "ghost-local.db"
        assert resolve_database_path("sqlite:///ghost-local.db", data_dir=data_dir) == data_dir / "ghost-local.db"

    def test_unsupported_database_scheme_is_explicit(self, tmp_path):
        with pytest.raises(ValueError, match="Unsupported DATABASE_URL scheme"):
            resolve_database_path("postgresql://user:pass@localhost/ghost", data_dir=tmp_path)

    def test_doctor_checks_return_structured_results(self, tmp_path):
        environ = {"GHOST_HOME": str(tmp_path / "home")}
        runtime = build_runtime(environ, cwd=tmp_path)
        checks = run_doctor_checks(runtime, environ)
        names = {check.name for check in checks}

        assert "database" in names
        assert "enabled modules" in names
        assert "GHOST_SECRET_KEY" in names
        assert "GHOST_HOST" in names
        assert "GHOST_API_TOKEN" in names

        summary = summarize_doctor_checks(checks).to_dict()
        assert isinstance(summary["ok"], bool)
        assert isinstance(summary["error_count"], int)
        assert isinstance(summary["warning_count"], int)
        assert {check["name"] for check in summary["checks"]} == names

    def test_doctor_cli_json_output(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GHOST_HOME", str(tmp_path / "home"))
        monkeypatch.setenv("GHOST_SECRET_KEY", "unit-test-secret-not-a-default")
        monkeypatch.setenv("GHOST_HOST", "127.0.0.1")
        monkeypatch.setenv("GHOST_API_TOKEN", "unit-test-api-token")
        monkeypatch.delenv("DATABASE_URL", raising=False)

        result = CliRunner().invoke(cli, ["doctor", "--json"])
        assert result.exit_code == 0
        payload = json.loads(result.output)
        assert payload["ok"] is True
        assert payload["error_count"] == 0
        assert "checks" in payload
        assert "Ghost Doctor" not in result.output

    def test_doctor_cli_json_exits_nonzero_on_hard_error(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GHOST_HOME", str(tmp_path / "home"))
        monkeypatch.delenv("GHOST_SECRET_KEY", raising=False)
        monkeypatch.delenv("GHOST_API_TOKEN", raising=False)
        monkeypatch.delenv("DATABASE_URL", raising=False)

        result = CliRunner().invoke(cli, ["doctor", "--json"])

        assert result.exit_code == 1
        assert json.loads(result.output)["ok"] is False

    def test_doctor_cli_human_output_exits_nonzero_on_hard_error(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GHOST_HOME", str(tmp_path / "home"))
        monkeypatch.delenv("GHOST_SECRET_KEY", raising=False)
        monkeypatch.delenv("GHOST_API_TOKEN", raising=False)
        monkeypatch.delenv("DATABASE_URL", raising=False)

        result = CliRunner().invoke(cli, ["doctor"])

        assert result.exit_code == 1
        assert "FAIL" in result.output

    def test_doctor_reports_unsupported_database_override(self, tmp_path):
        environ = {
            "GHOST_HOME": str(tmp_path / "home"),
            "DATABASE_URL": "postgresql://user:pass@localhost/ghost",
        }
        with pytest.raises(ValueError, match="Unsupported DATABASE_URL scheme"):
            build_runtime(environ, cwd=tmp_path)

        from ghost.cli import doctor as doctor_command

        result = CliRunner().invoke(doctor_command, ["--json"], env=environ)
        assert result.exit_code == 1
        payload = json.loads(result.output)
        assert payload["ok"] is False
        assert "Unsupported DATABASE_URL scheme 'postgresql'" in payload["checks"][0]["detail"]
        assert has_error([]) is False


class TestReportProvenance:
    def test_json_report_includes_provenance(self, tmp_path):
        payload = case_payload(
            id="report-case",
            target="johndoe",
            scope="consented demo",
            authorized_use=True,
            findings={
                "username": {
                    "profiles": [
                        {"platform": "GitHub", "url": "https://github.com/johndoe", "status": "found"},
                        {"platform": "GitHub", "url": "https://github.com/johndoe", "status": "found"},
                    ]
                },
                "social": {"error": "rate limited"},
            },
        )
        output = tmp_path / "report.json"
        runtime = build_runtime({"GHOST_HOME": str(tmp_path / "home")}, cwd=tmp_path)
        Reporter(runtime.layout).generate(payload, "json", output)

        data = json.loads(output.read_text())
        provenance = data["provenance"]
        assert provenance["modules_run"] == ["social", "username"]
        assert provenance["scope"] == "consented demo"
        assert provenance["authorized_use"] is True
        assert provenance["source_urls"] == ["https://github.com/johndoe"]
        assert provenance["source_url_count"] == 1
        assert provenance["module_errors"] == {"social": "rate limited"}


class TestApiSafetyGates:
    def _client(self, tmp_path):
        runtime = build_runtime(
            {
                "GHOST_HOME": str(tmp_path / "home"),
                "GHOST_SECRET_KEY": _TEST_SECRET,
                "GHOST_API_TOKEN": _TEST_API_TOKEN,
                "GHOST_DEBUG": "false",
            },
            cwd=tmp_path,
        )
        runtime.collectors = registry_for(
            FakeCollector("username", payload={"username": "johndoe", "found_count": 0, "profiles": []})
        )
        return create_app(runtime).test_client()

    def test_api_requires_authorized_use_acknowledgement(self, tmp_path):
        client = self._client(tmp_path)
        response = client.post(
            "/api/investigate",
            json={"target": "johndoe", "input_type": "username"},
            headers={"X-Ghost-Token": _TEST_API_TOKEN},
        )

        assert response.status_code == 400
        assert response.get_json()["error"] == "authorized_use must be true for API investigations"

    def test_api_accepts_authorized_scope(self, tmp_path):
        client = self._client(tmp_path)
        response = client.post(
            "/api/investigate",
            json={
                "target": "johndoe",
                "input_type": "username",
                "authorized_use": True,
                "scope": "self-audit",
                "modules": ["username"],
            },
            headers={"Authorization": f"Bearer {_TEST_API_TOKEN}"},
        )

        assert response.status_code == 202
        assert response.get_json()["status"] == "running"


class TestCliCaseCommands:
    def test_cli_list_outputs_saved_case(self, store):
        store.save_case(
            case_payload(id="list-case", target="johndoe", scope="self-audit", authorized_use=True, risk_score=0.25)
        )

        result = CliRunner().invoke(cli, ["list", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data[0]["target"] == "johndoe"
        assert data[0]["scope"] == "self-audit"
        assert data[0]["authorized_use"] is True

    def test_cli_show_accepts_unique_prefix(self, store):
        store.save_case(
            case_payload(id="janedoe1-case", target="janedoe", scope="consented demo", summary="Found public profiles.")
        )

        result = CliRunner().invoke(cli, ["show", "janedoe1", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["id"] == "janedoe1-case"
        assert data["summary"] == "Found public profiles."

    def test_cli_export_writes_portable_case_file(self, store, tmp_path):
        store.save_case(
            case_payload(id="exportme1", target="exportme", scope="client-owned audit", summary="Portable case.")
        )
        output = tmp_path / "case.json"

        result = CliRunner().invoke(cli, ["export", "exportme1", "--output", str(output)])

        assert result.exit_code == 0
        data = json.loads(output.read_text())
        assert data["id"] == "exportme1"
        assert data["target"] == "exportme"
        assert data["scope"] == "client-owned audit"

    def test_cli_import_rejects_existing_case_without_replace(self, store, tmp_path):
        payload = case_payload(id="importme1", target="importme")
        store.save_case(payload)
        case_file = tmp_path / "case.json"
        case_file.write_text(json.dumps(payload), encoding="utf-8")

        result = CliRunner().invoke(cli, ["import", str(case_file)])

        assert result.exit_code != 0
        assert "already exists" in result.output

    def test_cli_import_with_replace_updates_case(self, store, tmp_path):
        payload = case_payload(id="replace-case", target="old-target")
        store.save_case(payload)
        exported = dict(payload)
        exported["target"] = "new-target"
        exported["summary"] = "Replaced case."
        case_file = tmp_path / "case.json"
        case_file.write_text(json.dumps(exported), encoding="utf-8")

        result = CliRunner().invoke(cli, ["import", str(case_file), "--replace"])

        assert result.exit_code == 0
        loaded = store.get("replace-case")
        assert loaded is not None
        assert loaded.target == "new-target"
        assert loaded.summary == "Replaced case."

    def test_cli_delete_removes_case_with_yes(self, store):
        store.save_case(case_payload(id="deleteme1", target="deleteme"))

        result = CliRunner().invoke(cli, ["delete", "deleteme1", "--yes"])

        assert result.exit_code == 0
        assert store.get("deleteme1") is None


class TestInvestigatePipeline:
    def test_investigate_username(self):
        registry = registry_for(
            FakeCollector(
                "username",
                payload={
                    "username": "johndoe",
                    "profiles": [{"platform": "GitHub", "url": "https://github.com/johndoe", "status": "found"}],
                    "found_count": 1,
                },
            ),
            FakeCollector("social", payload={"profiles": [], "total_found": 0}, experimental=True),
            FakeCollector("darkweb", payload={"results": []}, experimental=True),
        )
        result = investigate(
            InvestigationRequest(
                target="johndoe",
                input_type="username",
                modules=None,
                scope="authorized CLI investigation",
                authorized_use=True,
                use_ai=False,
            ),
            registry,
            parse_config({}),
        )

        assert result.status == "completed"
        assert result.target == "johndoe"
        assert "username" in result.findings
        assert "social" not in result.findings
        assert "darkweb" not in result.findings
        assert "johndoe" in result.summary
        assert registry["username"].calls == [("johndoe", "username")]
        assert registry["social"].calls == []
        assert registry["darkweb"].calls == []

    def test_progress_callback(self):
        events = []
        registry = registry_for(FakeCollector("username", payload={"username": "johndoe", "found_count": 0}))
        investigate(
            InvestigationRequest(
                target="johndoe",
                input_type="username",
                modules=["username"],
                scope="authorized CLI investigation",
                authorized_use=True,
                use_ai=False,
            ),
            registry,
            parse_config({}),
            progress=lambda stage, detail: events.append((stage, detail)),
        )
        assert events
