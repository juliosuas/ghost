"""Resolve Ghost home layout, private modes, and legacy database copy.

Path helpers take an explicit environ mapping. Nothing here runs at import.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import stat
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import unquote, urlparse

from platformdirs import user_data_dir

from ghost1.config import ConfigError, env_value
from ghost1.domain import Layout, is_safe_case_id

logger = logging.getLogger(__name__)

DIR_MODE = 0o700
DB_MODE = 0o600

SOURCE_DATABASE_URL = "DATABASE_URL"
SOURCE_GHOST_HOME = "GHOST_HOME"
SOURCE_PLATFORMDIRS = "platformdirs"

# Legacy installs wrote ghost.db inside the original package tree.
_PACKAGE_ROOT = Path(__file__).resolve().parent.parent
LEGACY_DB_PATH = _PACKAGE_ROOT / "ghost" / "data" / "ghost.db"
LEGACY_REPORTS_DIR = _PACKAGE_ROOT / "ghost" / "investigations"


def resolve_database_path(database_url: str, *, data_dir: Path) -> Path:
    """Resolve a SQLite DATABASE_URL against ``data_dir`` for relative paths."""
    parsed = urlparse(database_url)

    if parsed.scheme in ("", "sqlite"):
        if parsed.scheme == "":
            path = Path(database_url)
        elif parsed.netloc and parsed.netloc != "localhost":
            path = Path(unquote(parsed.netloc + parsed.path))
        else:
            raw_path = unquote(parsed.path)
            if raw_path.startswith("//"):
                raw_path = raw_path[1:]
            elif raw_path.startswith("/") and raw_path.count("/") == 1:
                raw_path = raw_path[1:]
            path = Path(raw_path)

        if str(path) in ("", ":memory:"):
            return Path(":memory:")
        if not path.is_absolute():
            path = data_dir / path
        return path

    raise ConfigError(f"Unsupported DATABASE_URL scheme '{parsed.scheme}'")


def resolve_home(environ: Mapping[str, str], *, cwd: Path | None = None) -> tuple[Path, str]:
    ghost_home = env_value(environ, "GHOST_HOME")
    if ghost_home:
        home = Path(ghost_home).expanduser()
        source = SOURCE_GHOST_HOME
    else:
        home = Path(user_data_dir("ghost"))
        source = SOURCE_PLATFORMDIRS
    if not home.is_absolute():
        base = Path.cwd() if cwd is None else cwd
        home = (base / home).resolve()
    return home, source


def resolve_layout(environ: Mapping[str, str], *, cwd: Path | None = None) -> Layout:
    """Return home, data, investigations, and database path for ``environ``."""
    home, home_source = resolve_home(environ, cwd=cwd)
    data_dir = home / "data"
    investigations_dir = home / "investigations"
    database_url = env_value(environ, "DATABASE_URL")
    if database_url:
        database_path = resolve_database_path(database_url, data_dir=data_dir)
        source = SOURCE_DATABASE_URL
    else:
        database_path = data_dir / "ghost.db"
        source = home_source
    return Layout(
        home=home,
        data_dir=data_dir,
        investigations_dir=investigations_dir,
        database_path=database_path,
        source=source,
    )


def data_path_doctor_detail(environ: Mapping[str, str], *, cwd: Path | None = None) -> str:
    database_url = env_value(environ, "DATABASE_URL")
    if database_url:
        try:
            layout = resolve_layout(environ, cwd=cwd)
        except ConfigError as exc:
            return f"{exc} (DATABASE_URL)"
        return f"{layout.database_path} (DATABASE_URL)"
    layout = resolve_layout(environ, cwd=cwd)
    return f"{layout.data_dir} ({layout.source})"


def _chmod(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError as exc:
        logger.warning("Could not set mode %o on %s: %s", mode, path, exc)


def ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    _chmod(path, DIR_MODE)


def ensure_private_home(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, DIR_MODE)
    except OSError as exc:
        logger.warning("Could not set mode 0700 on GHOST_HOME %s: %s", path, exc)
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        return
    try:
        owner = path.stat().st_uid
    except OSError as exc:
        logger.warning("Could not stat GHOST_HOME %s: %s", path, exc)
        return
    if owner != getuid():
        logger.warning("GHOST_HOME %s is not owned by the current user (uid %s)", path, getuid())


def restrict_db_file(path: Path) -> None:
    """Force an on-disk database file and WAL sidecars to mode 0600."""
    if str(path) == ":memory:":
        return
    candidates = [path, Path(str(path) + "-wal"), Path(str(path) + "-shm")]
    for candidate in candidates:
        if candidate.exists():
            _chmod(candidate, DB_MODE)


def _backup_sqlite(legacy: Path, temporary: Path) -> None:
    source = sqlite3.connect(legacy)
    try:
        target = sqlite3.connect(temporary)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def _copy_exclusive(temporary: Path, dest: Path) -> bool:
    fd = -1
    created = False
    try:
        fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, DB_MODE)
        created = True
        with temporary.open("rb") as src, os.fdopen(fd, "wb") as out:
            fd = -1
            shutil.copyfileobj(src, out)
        return True
    except FileExistsError:
        return False
    except OSError as exc:
        logger.warning(
            "Could not migrate legacy Ghost database to %s (%s); left the original in place",
            dest,
            exc,
        )
        if created:
            dest.unlink(missing_ok=True)
        return False
    finally:
        if fd >= 0:
            os.close(fd)


def _install_backup(temporary: Path, dest: Path) -> bool:
    try:
        os.link(temporary, dest)
        return True
    except FileExistsError:
        return False
    except OSError:
        return _copy_exclusive(temporary, dest)


def migrate_legacy_database(
    dest: Path,
    *,
    database_url: str | None = None,
    legacy_path: Path | None = None,
) -> bool:
    """Copy a legacy SQLite file to ``dest`` without moving or overwriting."""
    if database_url and database_url.strip():
        return False

    legacy = LEGACY_DB_PATH if legacy_path is None else legacy_path
    if not legacy.is_file():
        return False
    try:
        if legacy.resolve() == dest.resolve():
            return False
    except OSError:
        return False
    if dest.exists():
        return False

    ensure_private_dir(dest.parent)
    temporary = dest.with_name(f".{dest.name}.migrating")
    published = False
    try:
        try:
            _backup_sqlite(legacy, temporary)
            os.chmod(temporary, DB_MODE)
            published = _install_backup(temporary, dest)
        except (OSError, sqlite3.Error) as exc:
            logger.warning(
                "Could not migrate legacy Ghost database from %s to %s: %s",
                legacy,
                dest,
                exc,
            )
            return False
    finally:
        temporary.unlink(missing_ok=True)

    if not published:
        return False

    os.chmod(dest, DB_MODE)
    logger.warning(
        "Copied legacy Ghost database from %s to %s; left the original in place",
        legacy,
        dest,
    )
    return True


def legacy_reports_warning(*, reports_dir: Path | None = None) -> str | None:
    legacy_dir = LEGACY_REPORTS_DIR if reports_dir is None else reports_dir
    if not legacy_dir.is_dir():
        return None
    if not any(path.is_file() for path in legacy_dir.rglob("*")):
        return None
    return f"legacy reports remain in {legacy_dir} and were not migrated"


def relative_ghost_home_warning(environ: Mapping[str, str], *, cwd: Path | None = None) -> str | None:
    raw = env_value(environ, "GHOST_HOME")
    if not raw:
        return None
    expanded = Path(raw).expanduser()
    if expanded.is_absolute():
        return None
    base = Path.cwd() if cwd is None else cwd
    return f"{raw} is relative and resolves against the current working directory ({base})"


def prepare_storage(
    environ: Mapping[str, str],
    *,
    cwd: Path | None = None,
    legacy_path: Path | None = None,
) -> Layout:
    """Create the private home tree and optionally copy a legacy database."""
    layout = resolve_layout(environ, cwd=cwd)
    ensure_private_home(layout.home)
    ensure_private_dir(layout.data_dir)
    ensure_private_dir(layout.investigations_dir)
    if layout.source != SOURCE_DATABASE_URL and str(layout.database_path) != ":memory:":
        migrate_legacy_database(
            layout.database_path,
            database_url=env_value(environ, "DATABASE_URL"),
            legacy_path=legacy_path,
        )
    return layout


def mode_bits(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


__all__ = [
    "DB_MODE",
    "DIR_MODE",
    "LEGACY_DB_PATH",
    "Layout",
    "data_path_doctor_detail",
    "is_safe_case_id",
    "legacy_reports_warning",
    "migrate_legacy_database",
    "mode_bits",
    "prepare_storage",
    "relative_ghost_home_warning",
    "resolve_database_path",
    "resolve_layout",
    "restrict_db_file",
]
