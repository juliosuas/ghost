"""Investigation routing, experimental opt-in, and isolated collector failures."""

from __future__ import annotations

from ghost1.config import parse_config
from ghost1.domain import InvestigationRequest
from ghost1.investigate import investigate, parse_module_list, select_modules
from tests.ghost1.fakes import FakeCollector, FakeLlm, registry_for


def _config():
    return parse_config({"OPENAI_API_KEY": ""})


def _request(**overrides) -> InvestigationRequest:
    payload = {
        "target": "demo_user",
        "input_type": "username",
        "modules": None,
        "scope": "authorized CLI investigation",
        "authorized_use": True,
        "use_ai": False,
    }
    payload.update(overrides)
    return InvestigationRequest(**payload)


def test_parse_module_list_strips_and_drops_blanks():
    assert parse_module_list(None) is None
    assert parse_module_list(" username, social , ") == ["username", "social"]


def test_default_username_routing_excludes_experimental():
    registry = registry_for(
        FakeCollector("username"),
        FakeCollector("social", experimental=True),
        FakeCollector("darkweb", experimental=True),
        FakeCollector("email"),
    )
    selected = select_modules(_request(), registry, _config().enabled_modules)
    assert selected == ["username"]


def test_explicit_social_runs_even_when_not_enabled():
    registry = registry_for(
        FakeCollector("username", payload={"username": "demo_user", "found_count": 0}),
        FakeCollector("social", payload={"username": "demo_user", "profiles": [], "total_found": 0}, experimental=True),
    )
    result = investigate(_request(modules=["social"]), registry, _config())
    assert set(result.findings) == {"social"}
    assert registry["social"].calls == [("demo_user", "username")]
    assert registry["username"].calls == []


def test_unknown_module_names_are_dropped():
    registry = registry_for(FakeCollector("username", payload={"username": "demo_user"}))
    result = investigate(_request(modules=["nosuch", "username", "also-missing"]), registry, _config())
    assert set(result.findings) == {"username"}
    empty = investigate(_request(modules=["nosuch"]), registry, _config())
    assert empty.findings == {}
    assert empty.status == "completed"


def test_collector_failure_is_isolated():
    registry = registry_for(
        FakeCollector("username", error="platform timeout"),
        FakeCollector("email", payload={"email": "demo_user@example.com"}),
    )
    result = investigate(
        _request(target="demo_user@example.com", input_type="email", modules=["username", "email"]),
        registry,
        _config(),
    )
    assert result.status == "completed"
    assert result.findings["username"] == {"error": "platform timeout"}
    assert result.findings["email"]["email"] == "demo_user@example.com"
    assert any("username" in item for item in result.errors)


def test_auto_detects_email_and_runs_default_modules():
    registry = registry_for(
        FakeCollector("username", payload={"username": "demo_user"}),
        FakeCollector("email", payload={"email": "demo_user@example.com"}),
        FakeCollector("social", experimental=True),
    )
    result = investigate(
        _request(target="demo_user@example.com", input_type="auto"),
        registry,
        _config(),
    )
    assert result.input_type == "email"
    assert set(result.findings) == {"email", "username"}
    assert registry["social"].calls == []


def test_no_ai_request_flag_does_not_mutate_config():
    config = parse_config({"OPENAI_API_KEY": "sk-test-not-real"})
    llm = FakeLlm(responses=['{"risk_score": 0.99}'])
    registry = registry_for(FakeCollector("username", payload={"username": "demo_user", "found_count": 0}))
    result = investigate(_request(use_ai=False), registry, config, llm=llm)
    assert config.openai_api_key == "sk-test-not-real"
    assert llm.calls == []
    assert result.ai_analysis["risk_score"] == 0.1
    assert "demo_user" in result.summary
    assert result.authorized_use is True
