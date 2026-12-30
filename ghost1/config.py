"""Parse Ghost configuration from an explicit environ mapping.

This module performs no filesystem I/O at import time. Callers pass the
environ they want parsed. Dotenv loading belongs to the composition root.
"""

from __future__ import annotations

from collections.abc import Mapping

from ghost1.domain import DEFAULT_ENABLED_MODULES, EXPERIMENTAL_MODULES, Config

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

DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


class ConfigError(ValueError):
    """Raised when environ values cannot be parsed into Config or Layout."""


def env_value(environ: Mapping[str, str], name: str) -> str | None:
    """Return a stripped value, treating missing or blank as unset."""
    raw = environ.get(name)
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped or None


def env_or(environ: Mapping[str, str], name: str, default: str) -> str:
    value = env_value(environ, name)
    return default if value is None else value


def _parse_int(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = env_or(environ, name, str(default))
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc


def is_insecure_secret_key(value: str | None) -> bool:
    """Return True when a secret is missing or a known shippable placeholder."""
    if value is None:
        return True
    stripped = value.strip()
    if not stripped:
        return True
    return stripped.lower() in INSECURE_SECRET_DEFAULTS


def validate_secret_key(secret_key: str | None, *, debug: bool) -> None:
    if debug:
        return
    if is_insecure_secret_key(secret_key):
        raise ConfigError(
            "GHOST_SECRET_KEY is required outside debug and must not be an insecure "
            "default (for example 'ghost-dev-key'). Set a random value in .env."
        )


def validate_api_token(api_token: str | None) -> None:
    if not (api_token or "").strip():
        raise ConfigError(
            "GHOST_API_TOKEN is required to start the Flask API. "
            "Clients must send Authorization: Bearer <token> or X-Ghost-Token."
        )


def validate_flask_runtime(config: Config) -> None:
    """Fail closed before a Flask server would bind a port."""
    validate_secret_key(config.secret_key, debug=config.debug)
    validate_api_token(config.api_token)


def parse_config(environ: Mapping[str, str]) -> Config:
    """Build Config from ``environ``. Missing secrets stay empty."""
    debug_raw = environ.get("GHOST_DEBUG", "false")
    return Config(
        openai_api_key=environ.get("OPENAI_API_KEY", "") or "",
        openai_model=env_or(environ, "OPENAI_MODEL", "gpt-4o"),
        hibp_api_key=environ.get("HIBP_API_KEY", "") or "",
        shodan_api_key=environ.get("SHODAN_API_KEY", "") or "",
        google_api_key=environ.get("GOOGLE_API_KEY", "") or "",
        google_cx=environ.get("GOOGLE_CX", "") or "",
        twitter_bearer_token=environ.get("TWITTER_BEARER_TOKEN", "") or "",
        ipinfo_token=environ.get("IPINFO_TOKEN", "") or "",
        hunter_api_key=environ.get("HUNTER_API_KEY", "") or "",
        fullcontact_api_key=environ.get("FULLCONTACT_API_KEY", "") or "",
        host=env_or(environ, "GHOST_HOST", "127.0.0.1"),
        port=_parse_int(environ, "GHOST_PORT", 5000),
        debug=str(debug_raw).lower() == "true",
        secret_key=environ.get("GHOST_SECRET_KEY", "") or "",
        api_token=environ.get("GHOST_API_TOKEN", "") or "",
        database_url=env_value(environ, "DATABASE_URL") or "",
        rate_limit_requests=_parse_int(environ, "RATE_LIMIT_REQUESTS", 60),
        rate_limit_period=_parse_int(environ, "RATE_LIMIT_PERIOD", 60),
        enabled_modules=DEFAULT_ENABLED_MODULES,
        experimental_modules=EXPERIMENTAL_MODULES,
        request_timeout=30,
        max_concurrent_requests=20,
        user_agent=DEFAULT_USER_AGENT,
    )
