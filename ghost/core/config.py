"""Ghost configuration.

Importing this module does not create directories or open SQLite. Call
:func:`ensure_storage` from the CLI, API, or doctor before using data paths.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from ghost.core.paths import GhostLayout, prepare_storage

load_dotenv()

# Package root (code and templates). Writable data does not live here.
BASE_DIR = Path(__file__).resolve().parent.parent

# Placeholders that must never ship as a non-debug Flask secret.
INSECURE_SECRET_DEFAULTS = frozenset(
    {
        "ghost-dev-key",
        "change-this-to-a-random-string",
        "changeme",
        "secret",
        "secret-key",
        "dev-key",
        "development",
    }
)

_LAYOUT: GhostLayout | None = None


def ensure_storage() -> GhostLayout:
    """Create the private home and copy a legacy database when allowed."""
    global _LAYOUT
    if _LAYOUT is None:
        _LAYOUT = prepare_storage()
    return _LAYOUT


def reset_storage_cache() -> None:
    """Drop the cached layout. Tests use this after changing GHOST_HOME."""
    global _LAYOUT
    _LAYOUT = None


def current_layout() -> GhostLayout:
    """Return the prepared layout, creating it on first use."""
    return ensure_storage()


def __getattr__(name: str):
    layout_fields = {
        "DATA_DIR": "data_dir",
        "INVESTIGATIONS_DIR": "investigations_dir",
    }
    if name in layout_fields:
        return getattr(current_layout(), layout_fields[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _env_or(name: str, default: str) -> str:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value


def is_insecure_secret_key(value: str | None) -> bool:
    """Return True when a secret is missing or a known shippable placeholder."""
    if value is None:
        return True
    stripped = value.strip()
    if not stripped:
        return True
    return stripped.lower() in INSECURE_SECRET_DEFAULTS


def validate_secret_key(secret_key: str | None, *, debug: bool) -> None:
    """Reject missing/placeholder GHOST_SECRET_KEY outside debug."""
    if debug:
        return
    if is_insecure_secret_key(secret_key):
        raise ValueError(
            "GHOST_SECRET_KEY is required outside debug and must not be an insecure "
            "default (for example 'ghost-dev-key'). Set a random value in .env."
        )


def validate_api_token(api_token: str | None) -> None:
    """Reject a missing Flask API token. CLI-only use does not require this."""
    if not (api_token or "").strip():
        raise ValueError(
            "GHOST_API_TOKEN is required to start the Flask API. "
            "Clients must send Authorization: Bearer <token> or X-Ghost-Token."
        )


def validate_flask_runtime(cfg: "Config") -> None:
    """Fail closed before the Flask server binds a port."""
    validate_secret_key(cfg.secret_key, debug=cfg.debug)
    validate_api_token(cfg.api_token)


def _default_database_url() -> str:
    return os.getenv("DATABASE_URL", "")


@dataclass
class Config:
    """Central configuration for Ghost."""

    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o"))

    hibp_api_key: str = field(default_factory=lambda: os.getenv("HIBP_API_KEY", ""))
    shodan_api_key: str = field(default_factory=lambda: os.getenv("SHODAN_API_KEY", ""))
    google_api_key: str = field(default_factory=lambda: os.getenv("GOOGLE_API_KEY", ""))
    google_cx: str = field(default_factory=lambda: os.getenv("GOOGLE_CX", ""))
    twitter_bearer_token: str = field(default_factory=lambda: os.getenv("TWITTER_BEARER_TOKEN", ""))
    ipinfo_token: str = field(default_factory=lambda: os.getenv("IPINFO_TOKEN", ""))
    hunter_api_key: str = field(default_factory=lambda: os.getenv("HUNTER_API_KEY", ""))
    fullcontact_api_key: str = field(default_factory=lambda: os.getenv("FULLCONTACT_API_KEY", ""))

    host: str = field(default_factory=lambda: _env_or("GHOST_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(_env_or("GHOST_PORT", "5000")))
    debug: bool = field(default_factory=lambda: os.getenv("GHOST_DEBUG", "false").lower() == "true")
    secret_key: str = field(default_factory=lambda: os.getenv("GHOST_SECRET_KEY", ""))
    api_token: str = field(default_factory=lambda: os.getenv("GHOST_API_TOKEN", ""))

    database_url: str = field(default_factory=_default_database_url)

    rate_limit_requests: int = field(default_factory=lambda: int(_env_or("RATE_LIMIT_REQUESTS", "60")))
    rate_limit_period: int = field(default_factory=lambda: int(_env_or("RATE_LIMIT_PERIOD", "60")))

    enabled_modules: list = field(
        default_factory=lambda: ["username", "email", "phone", "domain", "image", "geolocation"]
    )

    request_timeout: int = 30
    max_concurrent_requests: int = 20
    user_agent: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

    def has_api_key(self, key_name: str) -> bool:
        return bool(getattr(self, key_name, ""))


config = Config()
