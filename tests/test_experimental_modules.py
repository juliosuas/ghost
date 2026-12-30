"""Experimental social/darkweb collectors are off by default and opt-in."""

from __future__ import annotations

from ghost.config import parse_config
from ghost.domain import DEFAULT_MODULES_BY_TYPE, EXPERIMENTAL_MODULES, InvestigationRequest
from ghost.investigate import investigate, select_modules
from tests.ghost1.fakes import FakeCollector, registry_for


def test_experimental_modules_constant():
    assert EXPERIMENTAL_MODULES == frozenset({"social", "darkweb"})


def test_input_type_defaults_exclude_experimental():
    for input_type, modules in DEFAULT_MODULES_BY_TYPE.items():
        overlap = EXPERIMENTAL_MODULES & set(modules)
        assert not overlap, f"{input_type} still auto-runs {sorted(overlap)}"


def test_default_enabled_modules_exclude_experimental():
    cfg = parse_config({})
    assert EXPERIMENTAL_MODULES.isdisjoint(cfg.enabled_modules)
    assert "username" in cfg.enabled_modules
    assert "email" in cfg.enabled_modules


def _request(**overrides) -> InvestigationRequest:
    payload = {
        "target": "johndoe",
        "input_type": "username",
        "modules": None,
        "scope": "authorized CLI investigation",
        "authorized_use": True,
        "use_ai": False,
    }
    payload.update(overrides)
    return InvestigationRequest(**payload)


class TestExperimentalOptIn:
    def test_username_default_does_not_run_social_or_darkweb(self):
        registry = registry_for(
            FakeCollector("username", payload={"username": "johndoe", "profiles": [], "found_count": 0}),
            FakeCollector("social", payload={"profiles": [], "total_found": 0}, experimental=True),
            FakeCollector("darkweb", payload={"results": []}, experimental=True),
        )
        result = investigate(_request(), registry, parse_config({}))

        assert registry["username"].calls == [("johndoe", "username")]
        assert registry["social"].calls == []
        assert registry["darkweb"].calls == []
        assert set(result.findings) == {"username"}

    def test_explicit_modules_social_runs_even_when_not_enabled(self):
        registry = registry_for(
            FakeCollector("username", payload={"username": "johndoe", "profiles": [], "found_count": 0}),
            FakeCollector("social", payload={"profiles": [], "total_found": 0}, experimental=True),
            FakeCollector("darkweb", payload={"results": []}, experimental=True),
        )
        selected = select_modules(_request(modules=["social"]), registry, parse_config({}).enabled_modules)
        result = investigate(_request(modules=["social"]), registry, parse_config({}))

        assert selected == ["social"]
        assert registry["social"].calls == [("johndoe", "username")]
        assert registry["darkweb"].calls == []
        assert registry["username"].calls == []
        assert "social" in result.findings
        assert "username" not in result.findings
