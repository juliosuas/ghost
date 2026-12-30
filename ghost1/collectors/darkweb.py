"""Experimental clearnet dark-web monitors: Ahmia, HIBP, Google CSE pastes, DeHashed stub."""

from __future__ import annotations

import asyncio
from typing import Any

from ghost1.collectors.protocol import CollectorPorts, resolve_ports
from ghost1.domain import Config

AHMIA_RESULT_CAP = 20
PASTE_HIT_CAP = 5
HIBP_USER_AGENT = "Ghost-OSINT-Platform"
PASTE_QUERIES = (
    ("PasteBin (Google)", 'site:pastebin.com "{target}"'),
    ("GitHub Gists", 'site:gist.github.com "{target}"'),
    ("Ghostbin", 'site:ghostbin.com "{target}"'),
)


def _section(result: Any) -> dict[str, Any]:
    if isinstance(result, Exception):
        return {"error": str(result)}
    return result


class DarkwebCollector:
    name = "darkweb"
    experimental = True

    def __init__(self, config: Config, ports: CollectorPorts | None = None) -> None:
        self.config = config
        self.ports = resolve_ports(config, ports)

    async def collect(self, target: str, input_type: str = "username") -> dict[str, Any]:
        results = await asyncio.gather(
            self._ahmia(target),
            self._breaches(target),
            self._pastes(target),
            self._dehashed(target),
            return_exceptions=True,
        )
        keys = ("ahmia", "breaches", "pastes", "dehashed")
        data: dict[str, Any] = {"target": target, "input_type": input_type}
        for key, result in zip(keys, results):
            data[key] = _section(result)
        return data

    async def _ahmia(self, query: str) -> dict[str, Any]:
        try:
            url = f"https://ahmia.fi/search/?q={query}"
            response = await self.ports.http.get(url, headers={"User-Agent": self.config.user_agent})
            if response.status == 200:
                from bs4 import BeautifulSoup

                soup = BeautifulSoup(response.text(), "html.parser")
                hits = []
                for item in soup.select("li.result"):
                    title_el = item.select_one("h4")
                    link_el = item.select_one("a")
                    desc_el = item.select_one("p")
                    if title_el and link_el:
                        hits.append(
                            {
                                "title": title_el.get_text(strip=True),
                                "url": link_el.get("href", ""),
                                "description": desc_el.get_text(strip=True) if desc_el else "",
                            }
                        )
                return {"results": hits[:AHMIA_RESULT_CAP], "count": len(hits)}
            return {"results": [], "error": f"Status {response.status}"}
        except Exception as exc:
            return {"results": [], "error": str(exc)}

    async def _breaches(self, target: str) -> dict[str, Any]:
        breaches: list[dict[str, Any]] = []
        keyed = self.config.has_api_key("hibp_api_key")
        if keyed:
            try:
                if "@" in target:
                    url = f"https://haveibeenpwned.com/api/v3/breachedaccount/{target}"
                else:
                    url = f"https://haveibeenpwned.com/api/v3/breachedaccount/{target}?truncateResponse=false"
                headers = {"hibp-api-key": self.config.hibp_api_key, "User-Agent": HIBP_USER_AGENT}
                response = await self.ports.http.get(url, headers=headers)
                if response.status == 200:
                    payload = response.json() or []
                    for item in payload:
                        breaches.append(
                            {
                                "name": item.get("Name"),
                                "title": item.get("Title"),
                                "date": item.get("BreachDate"),
                                "pwn_count": item.get("PwnCount"),
                                "data_classes": item.get("DataClasses", []),
                                "verified": item.get("IsVerified"),
                            }
                        )
                if "@" in target:
                    paste_url = f"https://haveibeenpwned.com/api/v3/pasteaccount/{target}"
                    paste_response = await self.ports.http.get(paste_url, headers=headers)
                    if paste_response.status == 200:
                        pastes = paste_response.json() or []
                        return {
                            "breaches": breaches,
                            "pastes_from_hibp": [
                                {
                                    "source": item.get("Source"),
                                    "title": item.get("Title"),
                                    "date": item.get("Date"),
                                    "email_count": item.get("EmailCount"),
                                }
                                for item in pastes
                            ],
                            "total_breaches": len(breaches),
                        }
            except Exception as exc:
                return {"error": str(exc), "breaches": []}
        return {
            "breaches": breaches,
            "total_breaches": len(breaches),
            "api_available": keyed,
        }

    async def _pastes(self, target: str) -> dict[str, Any]:
        pastes: list[dict[str, Any]] = []
        keyed = self.config.has_api_key("google_api_key") and self.config.has_api_key("google_cx")
        if keyed:
            for name, template in PASTE_QUERIES:
                try:
                    query = template.format(target=target)
                    url = (
                        "https://www.googleapis.com/customsearch/v1"
                        f"?key={self.config.google_api_key}"
                        f"&cx={self.config.google_cx}"
                        f"&q={query}"
                    )
                    response = await self.ports.http.get(url)
                    if response.status == 200:
                        payload = response.json() or {}
                        for item in payload.get("items", [])[:PASTE_HIT_CAP]:
                            pastes.append(
                                {
                                    "source": name,
                                    "title": item.get("title"),
                                    "url": item.get("link"),
                                    "snippet": item.get("snippet"),
                                }
                            )
                except Exception:
                    pass
        return {"pastes": pastes, "count": len(pastes)}

    async def _dehashed(self, target: str) -> dict[str, Any]:
        del target
        return {
            "available": False,
            "note": "DeHashed integration requires API credentials",
        }
