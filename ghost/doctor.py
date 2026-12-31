"""Local readiness checks for Ghost configuration and exposure gates.

Doctor reads live environ values for ``GHOST_SECRET_KEY``, ``GHOST_HOST``,
``GHOST_API_TOKEN``, and ``GHOST_CORS_ORIGINS`` so unset host stays distinct
from the Flask default and open CORS policies fail closed.
It does not start Flask and does not block CLI investigate.
"""

from __future__ import annotations

import importlib
import shutil
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

from ghost.config import env_value, is_insecure_secret_key
from ghost.domain import DoctorCheck, DoctorReport
from ghost.paths import data_path_doctor_detail, legacy_reports_warning, relative_ghost_home_warning

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _normalize_host(value: str) -> str:
    host = value.strip()
    if host.startswith("[") and host.endswith("]") and len(host) >= 2:
        host = host[1:-1]
    return host.lower()


def _import_ok(module_name: str) -> bool:
    try:
        importlib.import_module(module_name)
    except Exception:
        return False
    return True


def _database_check(runtime: object) -> DoctorCheck:
    path = runtime.layout.database_path
    try:
        runtime.store.init()
        if str(path) == ":memory:":
            connection = sqlite3.connect(":memory:")
        else:
            connection = sqlite3.connect(path)
        try:
            connection.execute("SELECT 1")
        finally:
            connection.close()
        return DoctorCheck(name="database", ok=True, detail=str(path), severity="error")
    except Exception as exc:
        return DoctorCheck(name="database", ok=False, detail=str(exc), severity="error")


def _secret_check(environ: Mapping[str, str]) -> DoctorCheck:
    raw = environ.get("GHOST_SECRET_KEY")
    value = env_value(environ, "GHOST_SECRET_KEY")
    if raw is None or value is None:
        return DoctorCheck(
            name="GHOST_SECRET_KEY",
            ok=False,
            detail="missing; set a random value before starting Flask (CLI-only investigate --authorized --no-ai does not need this)",
            severity="error",
        )
    if is_insecure_secret_key(value):
        return DoctorCheck(
            name="GHOST_SECRET_KEY",
            ok=False,
            detail="insecure default or empty; refuse ghost-dev-key / example placeholders",
            severity="error",
        )
    if len(value) < 16:
        return DoctorCheck(
            name="GHOST_SECRET_KEY",
            ok=False,
            detail="shorter than 16 characters; use a longer random value",
            severity="warn",
        )
    return DoctorCheck(name="GHOST_SECRET_KEY", ok=True, detail="set", severity="error")


def _host_check(environ: Mapping[str, str]) -> DoctorCheck:
    raw = environ.get("GHOST_HOST")
    value = env_value(environ, "GHOST_HOST")
    if raw is None or value is None:
        return DoctorCheck(
            name="GHOST_HOST",
            ok=True,
            detail="unset (CLI-only OK; set 127.0.0.1 or localhost before starting Flask)",
            severity="error",
        )
    host = _normalize_host(value)
    if host in LOOPBACK_HOSTS:
        return DoctorCheck(name="GHOST_HOST", ok=True, detail=value, severity="error")
    return DoctorCheck(
        name="GHOST_HOST",
        ok=False,
        detail=f"{value} is not a loopback bind address",
        severity="error",
    )


def _token_check(environ: Mapping[str, str]) -> DoctorCheck:
    value = env_value(environ, "GHOST_API_TOKEN")
    if value is None:
        return DoctorCheck(
            name="GHOST_API_TOKEN",
            ok=False,
            detail="empty; required for API readiness",
            severity="error",
        )
    return DoctorCheck(name="GHOST_API_TOKEN", ok=True, detail="set", severity="error")


def _is_loopback_origin(origin: str) -> bool:
    candidate = origin.strip()
    if not candidate or candidate == "*":
        return False
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    return _normalize_host(parsed.hostname) in LOOPBACK_HOSTS


def _cors_check(environ: Mapping[str, str]) -> DoctorCheck:
    value = env_value(environ, "GHOST_CORS_ORIGINS")
    if value is None:
        return DoctorCheck(
            name="CORS policy",
            ok=True,
            detail="loopback-only (127.0.0.1 / localhost)",
            severity="error",
        )
    origins = [item.strip() for item in value.split(",") if item.strip()]
    if not origins:
        return DoctorCheck(
            name="CORS policy",
            ok=True,
            detail="loopback-only (127.0.0.1 / localhost)",
            severity="error",
        )
    unsafe = [origin for origin in origins if not _is_loopback_origin(origin)]
    if unsafe:
        return DoctorCheck(
            name="CORS policy",
            ok=False,
            detail=f"unsafe origin(s): {', '.join(unsafe)}; wildcard '*' and non-loopback origins are refused",
            severity="error",
        )
    return DoctorCheck(
        name="CORS policy",
        ok=True,
        detail=f"loopback-only ({', '.join(origins)})",
        severity="error",
    )


def run_doctor_checks(
    runtime: object,
    environ: Mapping[str, str],
    *,
    cwd: Path | None = None,
) -> list[DoctorCheck]:
    checks = [
        _database_check(runtime),
        _secret_check(environ),
        _host_check(environ),
        _token_check(environ),
        _cors_check(environ),
        DoctorCheck(
            name="OpenAI key",
            ok=bool(env_value(environ, "OPENAI_API_KEY") or runtime.config.openai_api_key),
            detail=(
                "set"
                if (env_value(environ, "OPENAI_API_KEY") or runtime.config.openai_api_key)
                else "missing; fallback summaries still work"
            ),
            severity="warn",
        ),
        DoctorCheck(
            name="HTTP collection",
            ok=_import_ok("aiohttp"),
            detail="aiohttp" if _import_ok("aiohttp") else "aiohttp is not importable",
            severity="error",
        ),
        DoctorCheck(
            name="CLI UI",
            ok=_import_ok("rich"),
            detail="rich" if _import_ok("rich") else "rich is not importable",
            severity="error",
        ),
        DoctorCheck(
            name="REST API",
            ok=_import_ok("flask"),
            detail="flask" if _import_ok("flask") else "flask is not importable",
            severity="error",
        ),
        DoctorCheck(
            name="Phone module",
            ok=_import_ok("phonenumbers"),
            detail="phonenumbers" if _import_ok("phonenumbers") else "phonenumbers is not importable",
            severity="error",
        ),
        DoctorCheck(
            name="Domain DNS module",
            ok=_import_ok("dns"),
            detail="dns" if _import_ok("dns") else "dns is not importable",
            severity="error",
        ),
        DoctorCheck(
            name="Sherlock optional username coverage",
            ok=shutil.which("sherlock") is not None,
            detail=("installed" if shutil.which("sherlock") else "not installed; built-in platform checks still run"),
            severity="warn",
        ),
        DoctorCheck(
            name="enabled modules",
            ok=bool(runtime.config.enabled_modules),
            detail=(
                ", ".join(runtime.config.enabled_modules) if runtime.config.enabled_modules else "no enabled modules"
            ),
            severity="error",
        ),
        DoctorCheck(
            name="data path",
            ok=True,
            detail=data_path_doctor_detail(environ, cwd=cwd),
            severity="warn",
        ),
    ]
    legacy = legacy_reports_warning()
    if legacy:
        checks.append(DoctorCheck(name="legacy reports", ok=False, detail=legacy, severity="warn"))
    relative = relative_ghost_home_warning(environ, cwd=cwd)
    if relative:
        checks.append(DoctorCheck(name="GHOST_HOME", ok=False, detail=relative, severity="warn"))
    return checks


def summarize_doctor_checks(checks: list[DoctorCheck]) -> DoctorReport:
    error_count = sum(1 for check in checks if not check.ok and check.severity == "error")
    warning_count = sum(1 for check in checks if not check.ok and check.severity == "warn")
    return DoctorReport(
        ok=error_count == 0,
        error_count=error_count,
        warning_count=warning_count,
        checks=tuple(checks),
    )


def has_error(checks: list[DoctorCheck]) -> bool:
    return any(not check.ok and check.severity == "error" for check in checks)
