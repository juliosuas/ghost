"""Heuristic correlation, analysis, and summaries, with optional OpenAI.

``use_ai`` is a request flag. This module never mutates Config or process
globals to implement ``--no-ai``. Missing keys and LLM failures fall back to
local heuristics.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from ghost1.domain import Config, Correlations

ANALYSIS_FINDINGS_LIMIT = 10_000
CORRELATION_FINDINGS_LIMIT = 8_000
SUMMARY_FINDINGS_LIMIT = 5_000
SUMMARY_CONTEXT_LIMIT = 3_000

HEURISTIC_NOTE = "Basic analysis — configure OPENAI_API_KEY for AI-powered insights"
AI_CORRELATION_NOTE = "AI correlation unavailable — no API key configured"

LlmComplete = Callable[[str, str, int], str]


class SupportsComplete(Protocol):
    def complete(self, system: str, user: str, max_tokens: int) -> str: ...


def truncate_json(value: Any, limit: int) -> str:
    text = json.dumps(value, default=str, ensure_ascii=False)
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def risk_level(score: float) -> str:
    if score < 0.3:
        return "low"
    if score < 0.6:
        return "medium"
    if score < 0.85:
        return "high"
    return "critical"


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _profile_count(findings: Mapping[str, Any]) -> int:
    total = 0
    username = _as_mapping(findings.get("username"))
    if isinstance(username.get("found_count"), int):
        total += int(username["found_count"])
    elif isinstance(username.get("profiles"), list):
        total += len(username["profiles"])
    social = _as_mapping(findings.get("social"))
    if isinstance(social.get("total_found"), int):
        total += int(social["total_found"])
    elif isinstance(social.get("profiles"), list):
        total += len(social["profiles"])
    ingest = _as_mapping(findings.get("ingest"))
    records = ingest.get("records")
    if isinstance(records, list):
        total += sum(1 for record in records if isinstance(record, Mapping) and record.get("status") == "Claimed")
    return total


def _breach_count(findings: Mapping[str, Any]) -> int:
    total = 0
    for module_name in ("email", "darkweb"):
        module = _as_mapping(findings.get(module_name))
        breaches = module.get("breaches")
        if isinstance(breaches, Mapping):
            items = breaches.get("breaches")
            if isinstance(items, list):
                total += len(items)
            elif isinstance(breaches.get("total"), int):
                total += int(breaches["total"])
        elif isinstance(breaches, list):
            total += len(breaches)
    return total


def _locations_from_findings(findings: Mapping[str, Any]) -> list[dict[str, Any]]:
    locations: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(source: str, field: str, value: Any) -> None:
        if value in (None, "", [], {}):
            return
        text = str(value)
        key = (field, text)
        if key in seen:
            return
        seen.add(key)
        locations.append({"source": source, "field": field, "value": text})

    for module_name, payload in findings.items():
        module = _as_mapping(payload)
        for field in ("location", "city", "country", "region"):
            if field in module:
                add(module_name, field, module.get(field))
        geo = _as_mapping(module.get("geolocation"))
        for field in ("city", "country", "region", "loc"):
            if field in geo:
                add(module_name, field, geo.get(field))
        lat = module.get("lat", geo.get("lat", geo.get("latitude")))
        lon = module.get("lon", geo.get("lon", geo.get("longitude")))
        if lat is not None and lon is not None:
            add(module_name, "coordinates", f"{lat},{lon}")
        parsed = _as_mapping(module.get("parsed"))
        if parsed.get("location"):
            add(module_name, "location", parsed.get("location"))
        gravatar = _as_mapping(module.get("gravatar"))
        if gravatar.get("location"):
            add(module_name, "location", gravatar.get("location"))
        exif_geo = _as_mapping(module.get("geolocation") if module_name == "image" else None)
        if module_name == "image":
            image_geo = _as_mapping(payload.get("geolocation") if isinstance(payload, Mapping) else None)
            if image_geo.get("latitude") is not None and image_geo.get("longitude") is not None:
                add("image", "coordinates", f"{image_geo.get('latitude')},{image_geo.get('longitude')}")
            if image_geo.get("address"):
                add("image", "location", image_geo.get("address"))
        del exif_geo
    return locations


def _identities_from_findings(findings: Mapping[str, Any]) -> list[dict[str, Any]]:
    buckets: dict[tuple[str, str], dict[str, Any]] = {}

    def add(kind: str, value: Any, source: str, confidence: float) -> None:
        if not isinstance(value, str):
            return
        text = value.strip()
        if not text:
            return
        key_value = text.lower() if kind in {"name", "username", "email"} else text
        key = (kind, key_value)
        current = buckets.get(key)
        if current is None:
            buckets[key] = {
                "type": kind,
                "value": key_value if kind == "name" else text,
                "sources": [source],
                "confidence": confidence,
            }
            return
        if source not in current["sources"]:
            current["sources"].append(source)
            current["confidence"] = min(0.99, float(current["confidence"]) + 0.1)

    for module_name, payload in findings.items():
        module = _as_mapping(payload)
        add("username", module.get("username"), module_name, 0.7)
        add("email", module.get("email"), module_name, 0.8)
        add("name", module.get("display_name") or module.get("name"), module_name, 0.6)
        profiles = module.get("profiles")
        if isinstance(profiles, list):
            for profile in profiles:
                item = _as_mapping(profile)
                add("username", item.get("username"), module_name, 0.7)
                add("name", item.get("display_name") or item.get("name"), module_name, 0.6)
        gravatar = _as_mapping(module.get("gravatar"))
        add("name", gravatar.get("display_name"), module_name, 0.6)
        add("email", gravatar.get("email"), module_name, 0.7)
    identities = list(buckets.values())
    identities.sort(key=lambda item: (item["type"], str(item["value"])))
    return identities


def _connections_from_findings(findings: Mapping[str, Any]) -> list[dict[str, Any]]:
    connections: list[dict[str, Any]] = []
    username = _as_mapping(findings.get("username"))
    profiles = username.get("profiles")
    if isinstance(profiles, list):
        for profile in profiles:
            item = _as_mapping(profile)
            if item.get("status") not in (None, "found", "synthetic", "Claimed") and item.get("platform"):
                continue
            if item.get("platform") or item.get("url"):
                connections.append(
                    {
                        "type": "profile",
                        "platform": item.get("platform"),
                        "url": item.get("url"),
                        "source": "username",
                    }
                )
    social = _as_mapping(findings.get("social"))
    social_profiles = social.get("profiles")
    if isinstance(social_profiles, list):
        for profile in social_profiles:
            item = _as_mapping(profile)
            connections.append(
                {
                    "type": "profile",
                    "platform": item.get("platform"),
                    "url": item.get("url"),
                    "source": "social",
                }
            )
    return connections


def _timeline_from_findings(findings: Mapping[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []

    def add(date: Any, event: str, source: str) -> None:
        if not date:
            return
        events.append({"date": str(date), "event": event, "source": source})

    for module_name, payload in findings.items():
        module = _as_mapping(payload)
        add(module.get("created_at"), f"{module_name} account created", module_name)
        add(module.get("last_active"), f"{module_name} last active", module_name)
        whois = _as_mapping(module.get("whois"))
        add(whois.get("creation_date"), "domain created", module_name)
        add(whois.get("expiration_date"), "domain expires", module_name)
        breaches = module.get("breaches")
        items: list[Any] = []
        if isinstance(breaches, Mapping) and isinstance(breaches.get("breaches"), list):
            items = breaches["breaches"]
        elif isinstance(breaches, list):
            items = breaches
        for breach in items:
            item = _as_mapping(breach)
            add(item.get("date"), f"breach {item.get('name') or 'record'}", module_name)
        wayback = _as_mapping(module.get("wayback"))
        add(wayback.get("first_seen") or wayback.get("timestamp"), "wayback snapshot", module_name)
    events.sort(key=lambda item: item["date"])
    return events


def heuristic_correlations(findings: Mapping[str, Any], *, use_ai: bool, has_key: bool) -> dict[str, Any]:
    insights: Any
    if use_ai and has_key:
        insights = []
    else:
        insights = {"note": AI_CORRELATION_NOTE}
    return {
        "identities": _identities_from_findings(findings),
        "connections": _connections_from_findings(findings),
        "timeline": _timeline_from_findings(findings),
        "locations": _locations_from_findings(findings),
        "ai_insights": insights,
    }


def heuristic_analysis(findings: Mapping[str, Any], correlations: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if not findings:
        score = 0.1
    else:
        score = 0.1
        platforms = _profile_count(findings)
        breaches = _breach_count(findings)
        if platforms:
            score += min(0.3, 0.02 * platforms)
        if breaches:
            score += min(0.4, 0.1 * breaches)
        darkweb = _as_mapping(findings.get("darkweb"))
        ahmia = _as_mapping(darkweb.get("ahmia"))
        results = ahmia.get("results")
        if isinstance(results, list) and results:
            score += 0.1
        score = min(1.0, round(score, 2))
    platforms = _profile_count(findings)
    breaches = _breach_count(findings)
    locations = list((correlations or {}).get("locations") or _locations_from_findings(findings))
    factors = [
        f"Found on {platforms} platforms",
        "No known breaches" if breaches == 0 else f"{breaches} breach records",
        "No location data found" if not locations else f"{len(locations)} location signals",
    ]
    return {
        "risk_score": score if findings else 0.1,
        "risk_assessment": {
            "risk_score": score if findings else 0.1,
            "risk_level": risk_level(score if findings else 0.1),
            "risk_factors": factors,
        },
        "digital_footprint": {
            "platform_count": platforms,
            "breach_exposure": breaches,
            "locations_found": locations,
        },
        "note": HEURISTIC_NOTE,
    }


def heuristic_summary(
    target: str,
    input_type: str,
    findings: Mapping[str, Any],
    risk_score: float,
) -> str:
    modules = len(findings)
    profiles = _profile_count(findings)
    level = risk_level(risk_score).upper()
    return (
        f"Investigation of {input_type} target: {target}\n\n"
        f"Data collected from {modules} intelligence modules. "
        f"Found {profiles} associated online profiles.\n\n"
        f"Overall risk assessment: {level} (score: {risk_score * 100:.1f}%)"
    )


def correlations_from_mapping(payload: Mapping[str, Any]) -> Correlations:
    return Correlations(
        identities=list(payload.get("identities") or []),
        connections=list(payload.get("connections") or []),
        timeline=list(payload.get("timeline") or []),
        locations=list(payload.get("locations") or []),
        ai_insights=payload.get("ai_insights") or {},
    )


class OpenAIClient:
    """Thin chat-completions adapter. Tests inject a fake instead."""

    def __init__(self, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    def complete(self, system: str, user: str, max_tokens: int) -> str:
        from openai import OpenAI

        client = OpenAI(api_key=self._api_key)
        response = client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_tokens=max_tokens,
            temperature=0.2,
        )
        choice = response.choices[0].message.content if response.choices else None
        return choice or ""


def _parse_json_object(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
        stripped = stripped.strip()
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            payload = json.loads(stripped[start : end + 1])
        except json.JSONDecodeError:
            return None
    return payload if isinstance(payload, dict) else None


def _client_for(config: Config, use_ai: bool, llm: SupportsComplete | None) -> SupportsComplete | None:
    if not use_ai or not config.openai_api_key:
        return None
    if llm is not None:
        return llm
    return OpenAIClient(config.openai_api_key, config.openai_model)


def correlate(
    findings: Mapping[str, Any],
    config: Config,
    *,
    use_ai: bool,
    llm: SupportsComplete | None = None,
) -> dict[str, Any]:
    result = heuristic_correlations(findings, use_ai=use_ai, has_key=bool(config.openai_api_key))
    client = _client_for(config, use_ai, llm)
    if client is None:
        return result
    try:
        raw = client.complete(
            "Return JSON with keys identities, connections, timeline, locations, ai_insights.",
            truncate_json(findings, CORRELATION_FINDINGS_LIMIT),
            800,
        )
        parsed = _parse_json_object(raw)
        if parsed:
            for key in ("identities", "connections", "timeline", "locations"):
                if isinstance(parsed.get(key), list):
                    result[key] = parsed[key]
            if "ai_insights" in parsed:
                result["ai_insights"] = parsed["ai_insights"]
    except Exception as exc:
        result["ai_insights"] = {"error": str(exc)}
    return result


def analyze(
    target: str,
    input_type: str,
    findings: Mapping[str, Any],
    correlations: Mapping[str, Any],
    config: Config,
    *,
    use_ai: bool,
    llm: SupportsComplete | None = None,
) -> dict[str, Any]:
    del target, input_type
    fallback = heuristic_analysis(findings, correlations)
    client = _client_for(config, use_ai, llm)
    if client is None:
        return fallback
    try:
        raw = client.complete(
            "Return a JSON object with risk_score, risk_assessment, digital_footprint, key_findings, and profile.",
            truncate_json({"findings": findings, "correlations": correlations}, ANALYSIS_FINDINGS_LIMIT),
            900,
        )
        parsed = _parse_json_object(raw)
        if not parsed:
            fallback["error"] = "AI analysis returned invalid JSON"
            return fallback
        if "risk_score" not in parsed:
            parsed["risk_score"] = fallback["risk_score"]
        return parsed
    except Exception as exc:
        fallback["error"] = str(exc)
        return fallback


def summarize(
    investigation: Mapping[str, Any],
    config: Config,
    *,
    use_ai: bool,
    llm: SupportsComplete | None = None,
) -> str:
    fallback = heuristic_summary(
        str(investigation.get("target") or ""),
        str(investigation.get("input_type") or ""),
        _as_mapping(investigation.get("findings")),
        float(investigation.get("risk_score") or 0.1),
    )
    client = _client_for(config, use_ai, llm)
    if client is None:
        return fallback
    try:
        context = {
            "target": investigation.get("target"),
            "input_type": investigation.get("input_type"),
            "risk_score": investigation.get("risk_score"),
            "findings": investigation.get("findings"),
            "errors": investigation.get("errors"),
        }
        blob = truncate_json(context, SUMMARY_FINDINGS_LIMIT)
        raw = client.complete(
            "Write a short investigation summary paragraph.",
            blob[:SUMMARY_CONTEXT_LIMIT],
            400,
        )
        text = raw.strip()
        return text or fallback
    except Exception:
        return fallback
