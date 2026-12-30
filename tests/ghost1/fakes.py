"""Fake collectors and LLM clients for offline ghost1 engine tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class FakeCollector:
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    experimental: bool = False
    calls: list[tuple[str, str]] = field(default_factory=list)

    async def collect(self, target: str, input_type: str) -> dict[str, Any]:
        self.calls.append((target, input_type))
        if self.error:
            raise RuntimeError(self.error)
        return dict(self.payload)


@dataclass
class FakeLlm:
    responses: list[str] = field(default_factory=list)
    calls: list[tuple[str, str, int]] = field(default_factory=list)
    error: str | None = None

    def complete(self, system: str, user: str, max_tokens: int) -> str:
        self.calls.append((system, user, max_tokens))
        if self.error:
            raise RuntimeError(self.error)
        if not self.responses:
            return "{}"
        return self.responses.pop(0)


def registry_for(*collectors: FakeCollector) -> dict[str, FakeCollector]:
    return {collector.name: collector for collector in collectors}
