"""Collector registry for Ghost 1.0.

Eight named collectors. ``social`` and ``darkweb`` are experimental and stay
off unless a caller asks for them by name.
"""

from __future__ import annotations

from ghost1.collectors.darkweb import DarkwebCollector
from ghost1.collectors.domain import DomainCollector
from ghost1.collectors.email import EmailCollector
from ghost1.collectors.geolocation import GeolocationCollector
from ghost1.collectors.image import ImageCollector
from ghost1.collectors.phone import PhoneCollector
from ghost1.collectors.protocol import (
    COLLECTOR_NAMES,
    EXPERIMENTAL_COLLECTORS,
    Collector,
    CollectorPorts,
    default_ports,
)
from ghost1.collectors.social import SocialCollector
from ghost1.collectors.username import UsernameCollector
from ghost1.domain import Config

_COLLECTOR_TYPES = {
    "username": UsernameCollector,
    "email": EmailCollector,
    "phone": PhoneCollector,
    "domain": DomainCollector,
    "image": ImageCollector,
    "geolocation": GeolocationCollector,
    "social": SocialCollector,
    "darkweb": DarkwebCollector,
}


def list_collectors() -> tuple[str, ...]:
    return COLLECTOR_NAMES


def experimental_collectors() -> frozenset[str]:
    return EXPERIMENTAL_COLLECTORS


def build_registry(config: Config, ports: CollectorPorts | None = None) -> dict[str, Collector]:
    """Construct the eight collectors with shared Config and I/O ports."""
    resolved = ports if ports is not None else default_ports(config)
    registry: dict[str, Collector] = {}
    for name in COLLECTOR_NAMES:
        collector = _COLLECTOR_TYPES[name](config, resolved)
        registry[name] = collector
    return registry


__all__ = [
    "COLLECTOR_NAMES",
    "EXPERIMENTAL_COLLECTORS",
    "Collector",
    "CollectorPorts",
    "build_registry",
    "default_ports",
    "experimental_collectors",
    "list_collectors",
]
