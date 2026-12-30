"""Build the collector map the investigator runs."""

from __future__ import annotations

from ghost.core.config import Config
from ghost.modules.base import Collector
from ghost.modules.darkweb import DarkWebCollector
from ghost.modules.domain import DomainCollector
from ghost.modules.email import EmailCollector
from ghost.modules.geolocation import GeolocationCollector
from ghost.modules.image import ImageCollector
from ghost.modules.phone import PhoneCollector
from ghost.modules.social import SocialCollector
from ghost.modules.username import UsernameCollector


def build_collectors(config: Config) -> dict[str, Collector]:
    collectors: list[Collector] = [
        UsernameCollector(config),
        EmailCollector(config),
        PhoneCollector(config),
        SocialCollector(config),
        DomainCollector(config),
        ImageCollector(config),
        DarkWebCollector(config),
        GeolocationCollector(config),
    ]
    return {collector.name: collector for collector in collectors}
