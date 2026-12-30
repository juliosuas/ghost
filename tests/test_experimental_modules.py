"""Experimental social/darkweb collectors are off by default and opt-in."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from ghost.core.config import Config
from ghost.core.investigator import (
    EXPERIMENTAL_MODULES,
    INPUT_TYPE_MODULES,
    GhostInvestigator,
)
from ghost.modules.base import CollectorResult


def test_experimental_modules_constant():
    assert EXPERIMENTAL_MODULES == frozenset({"social", "darkweb"})


def test_input_type_defaults_exclude_experimental():
    for input_type, modules in INPUT_TYPE_MODULES.items():
        overlap = EXPERIMENTAL_MODULES & set(modules)
        assert not overlap, f"{input_type} still auto-runs {sorted(overlap)}"


def test_default_enabled_modules_exclude_experimental():
    cfg = Config()
    assert EXPERIMENTAL_MODULES.isdisjoint(cfg.enabled_modules)
    assert "username" in cfg.enabled_modules
    assert "email" in cfg.enabled_modules


def _collector(name: str, payload: dict):
    collector = MagicMock()
    collector.name = name
    collector.collect = AsyncMock(return_value=CollectorResult(name=name, data=payload))
    return collector


def _pipeline():
    collectors = {
        "username": _collector("username", {"username": "johndoe", "profiles": [], "found_count": 0}),
        "email": _collector("email", {}),
        "phone": _collector("phone", {}),
        "social": _collector("social", {"profiles": [], "total_found": 0}),
        "domain": _collector("domain", {}),
        "image": _collector("image", {}),
        "darkweb": _collector("darkweb", {"results": []}),
        "geolocation": _collector("geolocation", {}),
    }
    investigator = GhostInvestigator(collectors=collectors)
    investigator.correlator.correlate = AsyncMock(
        return_value={"identities": [], "connections": [], "timeline": [], "locations": []}
    )
    investigator.analyzer.analyze = AsyncMock(return_value={"risk_score": 0.0})
    investigator.summarizer.summarize = AsyncMock(return_value="ok")
    return investigator, collectors


class TestExperimentalOptIn:
    def test_username_default_does_not_run_social_or_darkweb(self):
        investigator, collectors = _pipeline()
        result = asyncio.run(investigator.investigate_async("johndoe", "username"))

        collectors["username"].collect.assert_called_once()
        collectors["social"].collect.assert_not_called()
        collectors["darkweb"].collect.assert_not_called()
        assert set(result.findings) == {"username"}

    def test_explicit_modules_social_runs_even_when_not_enabled(self):
        cfg = Config()
        cfg.enabled_modules = ["username", "email", "phone", "domain", "image", "geolocation"]
        investigator, collectors = _pipeline()
        investigator.config = cfg
        result = asyncio.run(investigator.investigate_async("johndoe", "username", modules=["social"]))

        collectors["social"].collect.assert_called_once()
        collectors["darkweb"].collect.assert_not_called()
        collectors["username"].collect.assert_not_called()
        assert "social" in result.findings
        assert "username" not in result.findings
