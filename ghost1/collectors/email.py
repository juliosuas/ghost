"""Email validation, optional keyed lookups, and public account probes."""

from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any

from ghost1.collectors.protocol import CollectorPorts, resolve_ports
from ghost1.domain import Config

EMAIL_PATTERN = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
HIBP_USER_AGENT = "Ghost-OSINT-Platform"
HUNTER_EMAIL_CAP = 10

PROVIDERS = {
    "gmail.com": "Google",
    "googlemail.com": "Google",
    "outlook.com": "Microsoft",
    "hotmail.com": "Microsoft",
    "live.com": "Microsoft",
    "yahoo.com": "Yahoo",
    "icloud.com": "Apple",
    "me.com": "Apple",
    "protonmail.com": "ProtonMail",
    "proton.me": "ProtonMail",
    "tutanota.com": "Tutanota",
    "aol.com": "AOL",
    "zoho.com": "Zoho",
    "yandex.com": "Yandex",
    "mail.ru": "Mail.ru",
}

DISPOSABLE_DOMAINS = frozenset(
    {
        "tempmail.com",
        "throwaway.email",
        "guerrillamail.com",
        "mailinator.com",
        "10minutemail.com",
        "trashmail.com",
        "yopmail.com",
        "sharklasers.com",
        "guerrillamailblock.com",
        "dispostable.com",
        "maildrop.cc",
        "temp-mail.org",
    }
)

ACCOUNT_PROBES = (
    ("Twitter/X", "https://api.twitter.com/i/users/email_available.json?email={}"),
    ("Spotify", "https://spclient.wg.spotify.com/signup/public/v1/account?validate=1&email={}"),
)


def _section(result: Any) -> dict[str, Any]:
    if isinstance(result, Exception):
        return {"error": str(result)}
    return result


class EmailCollector:
    name = "email"
    experimental = False

    def __init__(self, config: Config, ports: CollectorPorts | None = None) -> None:
        self.config = config
        self.ports = resolve_ports(config, ports)

    async def collect(self, target: str, input_type: str = "email") -> dict[str, Any]:
        del input_type
        email = target.strip().lower()
        results = await asyncio.gather(
            self._validate(email),
            self._breaches(email),
            self._accounts(email),
            self._domain(email),
            self._gravatar(email),
            return_exceptions=True,
        )
        return {
            "email": email,
            "validation": _section(results[0]),
            "breaches": _section(results[1]),
            "accounts": _section(results[2]),
            "domain": _section(results[3]),
            "gravatar": _section(results[4]),
        }

    async def _validate(self, email: str) -> dict[str, Any]:
        valid_format = bool(EMAIL_PATTERN.match(email))
        domain = email.split("@")[1] if "@" in email else ""
        mx_records: list[dict[str, Any]] = []
        if domain:
            try:
                mx_records = [
                    {"priority": priority, "host": host} for priority, host in self.ports.dns.resolve_mx(domain)
                ]
            except Exception:
                mx_records = []
        return {
            "valid_format": valid_format,
            "domain": domain,
            "mx_records": mx_records,
            "has_mx": len(mx_records) > 0,
            "provider": PROVIDERS.get(domain, "Custom/Corporate"),
            "disposable": domain in DISPOSABLE_DOMAINS,
        }

    async def _breaches(self, email: str) -> dict[str, Any]:
        keyed = self.config.has_api_key("hibp_api_key")
        breaches: list[dict[str, Any]] = []
        if keyed:
            try:
                url = f"https://haveibeenpwned.com/api/v3/breachedaccount/{email}"
                headers = {"hibp-api-key": self.config.hibp_api_key, "User-Agent": HIBP_USER_AGENT}
                response = await self.ports.http.get(url, headers=headers)
                if response.status == 200:
                    payload = response.json() or []
                    breaches = [
                        {
                            "name": item.get("Name"),
                            "date": item.get("BreachDate"),
                            "data_classes": item.get("DataClasses", []),
                            "verified": item.get("IsVerified", False),
                            "description": item.get("Description", ""),
                        }
                        for item in payload
                    ]
            except Exception as exc:
                return {"error": str(exc), "breaches": []}
        return {"total": len(breaches), "breaches": breaches, "api_available": keyed}

    async def _accounts(self, email: str) -> dict[str, Any]:
        accounts: list[dict[str, Any]] = []
        headers = {"User-Agent": self.config.user_agent}
        for service, template in ACCOUNT_PROBES:
            try:
                response = await self.ports.http.get(template.format(email), headers=headers)
                if response.status == 200:
                    response.json()
                    accounts.append({"service": service, "exists": True, "response_code": response.status})
            except Exception:
                pass
        if self.config.has_api_key("hunter_api_key"):
            try:
                domain = email.split("@")[1]
                url = (
                    "https://api.hunter.io/v2/domain-search"
                    f"?domain={domain}&api_key={self.config.hunter_api_key}"
                )
                response = await self.ports.http.get(url)
                if response.status == 200:
                    payload = response.json() or {}
                    emails = payload.get("data", {}).get("emails", [])
                    accounts.append(
                        {
                            "service": "Hunter.io",
                            "related_emails": [
                                {"email": item["value"], "type": item.get("type")}
                                for item in emails[:HUNTER_EMAIL_CAP]
                            ],
                        }
                    )
            except Exception:
                pass
        return {"accounts": accounts, "count": len(accounts)}

    async def _domain(self, email: str) -> dict[str, Any]:
        domain = email.split("@")[1] if "@" in email else ""
        info: dict[str, Any] = {"domain": domain}
        try:
            record = self.ports.whois.lookup(domain)
            info.update(
                {
                    "registrar": record.get("registrar"),
                    "creation_date": str(record["creation_date"]) if record.get("creation_date") else None,
                    "expiration_date": str(record["expiration_date"]) if record.get("expiration_date") else None,
                    "name_servers": record.get("name_servers") or [],
                    "org": record.get("org"),
                    "country": record.get("country"),
                }
            )
        except Exception as exc:
            info["whois_error"] = str(exc)
        return info

    async def _gravatar(self, email: str) -> dict[str, Any]:
        digest = hashlib.md5(email.strip().lower().encode()).hexdigest()
        profile_url = f"https://en.gravatar.com/{digest}.json"
        avatar_url = f"https://www.gravatar.com/avatar/{digest}"
        try:
            response = await self.ports.http.get(profile_url)
            if response.status == 200:
                payload = response.json() or {}
                entry = (payload.get("entry") or [{}])[0]
                return {
                    "exists": True,
                    "display_name": entry.get("displayName"),
                    "profile_url": entry.get("profileUrl"),
                    "avatar_url": avatar_url,
                    "about": entry.get("aboutMe"),
                    "location": entry.get("currentLocation"),
                    "accounts": [
                        {"service": account.get("shortname"), "url": account.get("url")}
                        for account in entry.get("accounts", [])
                    ],
                }
            return {"exists": False, "avatar_url": avatar_url + "?d=404"}
        except Exception as exc:
            return {"error": str(exc)}
