"""Heuristic analysis, correlation, summaries, and optional LLM fallbacks."""

from __future__ import annotations

from ghost1.analyze import analyze, correlate, heuristic_analysis, heuristic_summary, summarize
from ghost1.config import parse_config
from tests.ghost1.fakes import FakeLlm


def _config(**overrides: str):
    environ = {"OPENAI_API_KEY": "", "OPENAI_MODEL": "gpt-4o"}
    environ.update(overrides)
    return parse_config(environ)


def test_empty_findings_have_base_risk():
    result = heuristic_analysis({})
    assert result["risk_score"] == 0.1
    assert result["risk_assessment"]["risk_level"] == "low"
    assert "OPENAI_API_KEY" in result["note"]


def test_heuristic_summary_includes_target_and_type():
    text = heuristic_summary("demo_user", "username", {"username": {"found_count": 0}}, 0.1)
    assert "demo_user" in text
    assert "username" in text
    assert "LOW" in text


def test_correlate_without_ai_sets_note():
    payload = correlate({"username": {"username": "demo_user"}}, _config(), use_ai=False)
    assert payload["identities"]
    assert payload["ai_insights"]["note"]


def test_no_ai_does_not_call_llm_even_when_key_is_set():
    llm = FakeLlm(responses=['{"risk_score": 0.9}'])
    config = _config(OPENAI_API_KEY="sk-test-not-real")
    result = analyze("demo_user", "username", {}, {}, config, use_ai=False, llm=llm)
    assert llm.calls == []
    assert result["risk_score"] == 0.1
    summary = summarize(
        {"target": "demo_user", "input_type": "username", "risk_score": 0.1, "findings": {}, "errors": []},
        config,
        use_ai=False,
        llm=llm,
    )
    assert llm.calls == []
    assert "demo_user" in summary


def test_use_ai_with_key_calls_injected_llm():
    llm = FakeLlm(
        responses=[
            '{"identities": [], "connections": [], "timeline": [], "locations": [], "ai_insights": ["ok"]}',
            '{"risk_score": 0.42, "risk_assessment": {"risk_level": "medium"}}',
            "Synthetic summary for demo_user.",
        ]
    )
    config = _config(OPENAI_API_KEY="sk-test-not-real")
    findings = {"username": {"username": "demo_user", "found_count": 0}}
    correlations = correlate(findings, config, use_ai=True, llm=llm)
    analysis = analyze("demo_user", "username", findings, correlations, config, use_ai=True, llm=llm)
    summary = summarize(
        {
            "target": "demo_user",
            "input_type": "username",
            "risk_score": analysis["risk_score"],
            "findings": findings,
            "errors": [],
        },
        config,
        use_ai=True,
        llm=llm,
    )
    assert len(llm.calls) == 3
    assert analysis["risk_score"] == 0.42
    assert summary == "Synthetic summary for demo_user."


def test_llm_errors_fall_back_to_heuristics():
    llm = FakeLlm(error="upstream unavailable")
    config = _config(OPENAI_API_KEY="sk-test-not-real")
    analysis = analyze("demo_user", "username", {}, {}, config, use_ai=True, llm=llm)
    assert analysis["risk_score"] == 0.1
    assert "error" in analysis
    summary = summarize(
        {"target": "demo_user", "input_type": "username", "risk_score": 0.1, "findings": {}, "errors": []},
        config,
        use_ai=True,
        llm=llm,
    )
    assert "demo_user" in summary
