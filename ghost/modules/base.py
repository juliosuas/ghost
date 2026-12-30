"""Shared collector contract for Ghost modules.

Every collector receives a Config, exposes a stable name, and returns a
CollectorResult. Finding dictionaries keep the same keys the reports and
correlator already consume.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

import aiohttp

from ghost.core.config import Config


@dataclass(frozen=True)
class CollectorResult:
    """Outcome of one collector run."""

    name: str
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def as_finding(self) -> dict[str, Any]:
        if self.error:
            return {"error": self.error}
        return self.data


class Collector(Protocol):
    """Typed collector used by the investigator."""

    name: str

    async def collect(self, target: str, input_type: str) -> CollectorResult: ...


class BaseCollector:
    """Common HTTP setup for collectors. Subclasses implement collect()."""

    name: str = ""

    def __init__(self, config: Config):
        self.config = config
        self.timeout = aiohttp.ClientTimeout(total=config.request_timeout)

    def session(self) -> aiohttp.ClientSession:
        return aiohttp.ClientSession(timeout=self.timeout)

    async def get_json(self, session: aiohttp.ClientSession, url: str, *, headers: dict[str, str] | None = None):
        async with session.get(url, headers=headers or self.headers()) as resp:
            if resp.status != 200:
                return resp.status, None
            return resp.status, await resp.json()

    def headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"User-Agent": self.config.user_agent}
        if extra:
            headers.update(extra)
        return headers

    def ok(self, data: dict[str, Any]) -> CollectorResult:
        return CollectorResult(name=self.name, data=data)

    def fail(self, message: str) -> CollectorResult:
        return CollectorResult(name=self.name, error=message)
