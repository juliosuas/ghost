"""Collector registry for Ghost 1.0.

Eight named collectors. ``social`` and ``darkweb`` are experimental and stay
off unless a caller asks for them by name.
"""

from __future__ import annotations

from ghost.collectors.darkweb import DarkwebCollector
from ghost.collectors.domain import DomainCollector
from ghost.collectors.email import EmailCollector
from ghost.collectors.geolocation import GeolocationCollector
from ghost.collectors.image import ImageCollector
from ghost.collectors.phone import PhoneCollector
from ghost.collectors.protocol import (
    COLLECTOR_NAMES,
    EXPERIMENTAL_COLLECTORS,
    Collector,
    CollectorPorts,
    default_ports,
)
from ghost.collectors.social import SocialCollector
from ghost.collectors.username import UsernameCollector
from ghost.domain import Config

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
