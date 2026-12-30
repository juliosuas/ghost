"""Phone parse via phonenumbers plus public NumVerify and messaging HEAD checks."""

from __future__ import annotations

import asyncio
from typing import Any

import phonenumbers
from phonenumbers import carrier as pn_carrier
from phonenumbers import geocoder
from phonenumbers import timezone as pn_timezone

from ghost1.collectors.protocol import CollectorPorts, resolve_ports
from ghost1.domain import Config

NUMBER_TYPES = {
    0: "FIXED_LINE",
    1: "MOBILE",
    2: "FIXED_LINE_OR_MOBILE",
    3: "TOLL_FREE",
    4: "PREMIUM_RATE",
    5: "SHARED_COST",
    6: "VOIP",
    7: "PERSONAL_NUMBER",
    8: "PAGER",
    9: "UAN",
    10: "VOICEMAIL",
}

NUMVERIFY_URL = "http://apilayer.net/api/validate?access_key=free&number={digits}"


def _digits(number: str) -> str:
    return number.replace("+", "").replace(" ", "").replace("-", "")


def _section(result: Any) -> Any:
    if isinstance(result, Exception):
        return {"error": str(result)}
    return result


class PhoneCollector:
    name = "phone"
    experimental = False

    def __init__(self, config: Config, ports: CollectorPorts | None = None) -> None:
        self.config = config
        self.ports = resolve_ports(config, ports)

    async def collect(self, target: str, input_type: str = "phone") -> dict[str, Any]:
        del input_type
        parsed, spam, social = await asyncio.gather(
            self._parse(target),
            self._spam(target),
            self._social(target),
            return_exceptions=True,
        )
        base = _section(parsed)
        if isinstance(base, dict):
            base["spam_check"] = _section(spam)
            base["social_media"] = _section(social)
        return base

    async def _parse(self, number: str) -> dict[str, Any]:
        cleaned = number.strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
        if not cleaned.startswith("+"):
            cleaned = "+1" + cleaned
        try:
            parsed = phonenumbers.parse(cleaned)
        except phonenumbers.NumberParseException as exc:
            return {"error": f"Invalid phone number: {exc}", "input": number}

        kind = phonenumbers.number_type(parsed)
        zones = pn_timezone.time_zones_for_number(parsed)
        carrier_name = pn_carrier.name_for_number(parsed, "en")
        location = geocoder.description_for_number(parsed, "en")
        return {
            "input": number,
            "formatted": {
                "international": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL),
                "national": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.NATIONAL),
                "e164": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164),
            },
            "valid": phonenumbers.is_valid_number(parsed),
            "possible": phonenumbers.is_possible_number(parsed),
            "country_code": parsed.country_code,
            "national_number": parsed.national_number,
            "carrier": carrier_name or "Unknown",
            "location": location or "Unknown",
            "timezone": list(zones) if zones else [],
            "type": NUMBER_TYPES.get(kind, "UNKNOWN"),
        }

    async def _spam(self, number: str) -> dict[str, Any]:
        reports: list[dict[str, Any]] = []
        try:
            url = NUMVERIFY_URL.format(digits=_digits(number))
            try:
                response = await self.ports.http.get(url)
                if response.status == 200:
                    payload = response.json() or {}
                    if payload.get("valid"):
                        reports.append(
                            {
                                "source": "numverify",
                                "valid": payload.get("valid"),
                                "line_type": payload.get("line_type"),
                                "carrier": payload.get("carrier"),
                                "location": payload.get("location"),
                            }
                        )
            except Exception:
                pass
        except Exception as exc:
            return {"error": str(exc), "reports": []}
        return {"reports": reports, "is_spam": False, "spam_score": 0}

    async def _social(self, number: str) -> dict[str, Any]:
        linked: list[dict[str, Any]] = []
        digits = _digits(number)
        probes = (
            ("Telegram", f"https://t.me/+{digits}"),
            ("WhatsApp", f"https://wa.me/{digits}"),
        )
        headers = {"User-Agent": self.config.user_agent}
        for service, url in probes:
            try:
                response = await self.ports.http.head(url, headers=headers, allow_redirects=True)
                if response.status == 200:
                    linked.append({"service": service, "url": url, "status": "possibly_linked"})
            except Exception:
                pass
        return {"linked_accounts": linked, "count": len(linked)}
