"""Load a local Sherlock, Maigret, or Holehe export into a Ghost case.

The importer only opens the given path. It never contacts a remote host,
never launches those tools, and never starts an investigation. Parsing and
validation complete before SQLite is touched.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ghost1.store import Store

MAX_INGEST_BYTES = 50 * 1024 * 1024
PROVENANCE_KEYS = ("tool", "tool_version", "ingested_at", "source_sha256", "url")
SUPPORTED_TOOLS = ("sherlock", "maigret", "holehe")

SHERLOCK_CSV_HEADER = "username,name,url_main,url_user,exists,http_status,response_time_s"
SHERLOCK_EXISTS = ("Claimed", "Available", "Unknown", "Illegal", "WAF")
HOLEHE_STANDARD_HEADER = "name,domain,method,frequent_rate_limit,rateLimit,exists,emailrecovery,phoneNumber,others"
HOLEHE_ERROR_HEADER = "name,domain,rateLimit,error,exists,emailrecovery,phoneNumber,others"

_SGR = re.compile(r"\x1b\[[0-9;]*m")
_SHERLOCK_CHECK = re.compile(r"^\[\*\] Checking username (.+) on:$")
_SHERLOCK_HIT = re.compile(r"^\[\+\](?: \[\d+ms\])? (.+?): (\S+)$")
_SHERLOCK_MISS = re.compile(r"^\[-\](?: \[\d+ms\])? (.+?): (.+)$")
_SHERLOCK_DONE = re.compile(r"^\[\*\] Search completed with (\d+) results$")
_SHERLOCK_TOTAL = re.compile(r"^Total Websites Username Detected On : (\d+)$")
_HOLEHE_FILE = re.compile(r"^holehe_(\d+)_(.+)_results\.csv$")
_CASE_PAGE = 250


class IngestError(ValueError):
    """Raised when a report cannot be imported. The store is left unchanged."""


def _fail(message: str) -> None:
    raise IngestError(message)


@dataclass(frozen=True)
class IngestResult:
    investigation: dict[str, Any]
    imported_records: int
    source_sha256: str
    created: bool


@dataclass(frozen=True)
class ParsedExport:
    subject: str | None
    input_type: str
    records: list[dict[str, Any]]


def ingest_file(
    path: Path | str,
    tool: str,
    store: Store,
    *,
    case: str | None = None,
    scope: str = "authorized tool ingest",
    authorized_use: bool = False,
    ingested_at: datetime | None = None,
) -> IngestResult:
    """Parse one local export and attach its records to ``store``."""
    tool_name = _require_tool(tool)
    source = Path(path)
    _require_case_selector(case)

    payload = _read_export_bytes(source)
    digest = hashlib.sha256(payload).hexdigest()
    text = _decode_utf8(payload, source.name)
    stamped_at = _utc_instant(ingested_at)

    parsed = _parse_export(tool_name, text, source.name)
    records = [_stamp_record(row, tool_name, digest, stamped_at, source.name) for row in parsed.records]

    store.init()
    existing, named_target = (None, None)
    if case is not None:
        existing, named_target = _locate_case(store, case)

    if existing is None:
        target = named_target if named_target is not None else parsed.subject
        if not target:
            raise IngestError(
                f"{tool_name} report has no subject. Pass --case <id or name> to choose the case file"
            )
        case_id = _create_case(
            store,
            target=target,
            input_type=parsed.input_type,
            scope=scope,
            authorized_use=authorized_use,
            when=stamped_at,
            tool_name=tool_name,
            records=records,
        )
        created = True
    else:
        case_id = str(existing["id"])
        merged = _existing_ingest_records(existing) + records
        _append_records(store, case_id, merged, stamped_at, authorized_use)
        created = False

    stored = store.get(case_id)
    if stored is None:
        raise IngestError("Database write failed; import rolled back")
    return IngestResult(stored.to_dict(), len(records), digest, created)


def _require_tool(tool: str) -> str:
    name = (tool or "").strip().lower()
    if name not in SUPPORTED_TOOLS:
        allowed = ", ".join(SUPPORTED_TOOLS)
        raise IngestError(f"tool must be one of: {allowed}")
    return name


def _require_case_selector(case: str | None) -> None:
    if case is None:
        return
    if case == "" or case != case.strip():
        raise IngestError("--case must be a non-empty id or name without surrounding whitespace")


def _read_export_bytes(path: Path) -> bytes:
    if not path.is_file():
        raise IngestError(f"{path} is not a file")
    declared = path.stat().st_size
    if declared > MAX_INGEST_BYTES:
        raise IngestError(
            f"Refusing to read {path.name}: {declared} bytes exceeds the {MAX_INGEST_BYTES} byte ingest limit"
        )
    with path.open("rb") as handle:
        blob = handle.read(MAX_INGEST_BYTES + 1)
    if len(blob) > MAX_INGEST_BYTES:
        raise IngestError(
            f"Refusing to import {path.name}: file grew past the {MAX_INGEST_BYTES} byte ingest limit"
        )
    if blob == b"":
        raise IngestError(f"{path.name} is empty")
    return blob


def _decode_utf8(payload: bytes, filename: str) -> str:
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IngestError(f"{filename} is not valid UTF-8") from exc


def _utc_instant(value: datetime | None) -> datetime:
    moment = value if value is not None else datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise IngestError("ingested_at must be timezone-aware")
    return moment.astimezone(timezone.utc)


def _parse_export(tool: str, text: str, filename: str) -> ParsedExport:
    parsers = {
        "sherlock": lambda: _read_sherlock(text),
        "maigret": lambda: _read_maigret(text),
        "holehe": lambda: _read_holehe(text, filename),
    }
    return parsers[tool]()


def _stamp_record(
    record: dict[str, Any],
    tool: str,
    digest: str,
    when: datetime,
    filename: str,
) -> dict[str, Any]:
    url = record.get("url")
    if url is not None and not isinstance(url, str):
        raise IngestError("internal: record URL must be a string or null")
    provenance = {
        "tool": tool,
        "tool_version": None,
        "ingested_at": when.isoformat(),
        "source_sha256": digest,
        "url": url,
    }
    if tuple(provenance) != PROVENANCE_KEYS:
        raise IngestError("internal: provenance keys drifted")
    stamped = dict(record)
    stamped["tool"] = tool
    stamped["source_name"] = filename
    stamped["provenance"] = provenance
    return stamped


def _summaries(store: Store) -> list[Any]:
    collected: list[Any] = []
    offset = 0
    while True:
        page = store.list(limit=_CASE_PAGE, offset=offset)
        collected.extend(page)
        if len(page) < _CASE_PAGE:
            return collected
        offset += _CASE_PAGE


def _locate_case(store: Store, selector: str) -> tuple[dict[str, Any] | None, str | None]:
    exact = store.get(selector)
    if exact is not None:
        return exact.to_dict(), None

    rows = _summaries(store)
    prefix_hits = [row for row in rows if str(row.id).startswith(selector)]
    if len(prefix_hits) > 1:
        raise IngestError(f"Case prefix {selector!r} is ambiguous ({len(prefix_hits)} investigations)")
    if len(prefix_hits) == 1:
        loaded = store.get(prefix_hits[0].id)
        if loaded is None:
            raise IngestError(f"Case {selector!r} disappeared during ingest; nothing was written")
        return loaded.to_dict(), None

    name_hits = [row for row in rows if row.target == selector]
    if len(name_hits) > 1:
        raise IngestError(f"Case name {selector!r} matches {len(name_hits)} investigations")
    if len(name_hits) == 1:
        loaded = store.get(name_hits[0].id)
        if loaded is None:
            raise IngestError(f"Case {selector!r} disappeared during ingest; nothing was written")
        return loaded.to_dict(), None
    return None, selector


def _create_case(
    store: Store,
    *,
    target: str,
    input_type: str,
    scope: str,
    authorized_use: bool,
    when: datetime,
    tool_name: str,
    records: list[dict[str, Any]],
) -> str:
    case_id = str(uuid.uuid4())
    claimed = sum(1 for row in records if row.get("status") == "Claimed")
    document = {
        "id": case_id,
        "target": target,
        "input_type": input_type,
        "scope": scope,
        "authorized_use": authorized_use,
        "status": "completed",
        "started_at": when.isoformat(),
        "completed_at": when.isoformat(),
        "summary": f"Imported {len(records)} {tool_name} records ({claimed} claimed).",
        "risk_score": 0.0,
        "errors": [],
        "findings": {"ingest": {"records": records}},
    }
    try:
        store.save_case(document)
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError("Database write failed; import rolled back") from exc
    return case_id


def _existing_ingest_records(case: dict[str, Any]) -> list[dict[str, Any]]:
    findings = case.get("findings") or {}
    current = findings.get("ingest") if isinstance(findings, dict) else None
    if current is None:
        return []
    if not isinstance(current, dict) or not isinstance(current.get("records"), list):
        raise IngestError("Existing ingest findings are not a record list; refusing to import")
    rows = current["records"]
    copied: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            raise IngestError("Existing ingest findings are not a record list; refusing to import")
        copied.append(dict(item))
    return copied


def _append_records(
    store: Store,
    case_id: str,
    records: list[dict[str, Any]],
    when: datetime,
    mark_authorized: bool,
) -> None:
    try:
        store.attach_ingest(
            case_id,
            records,
            completed_at=when.isoformat(),
            mark_authorized=mark_authorized,
        )
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError("Database write failed; import rolled back") from exc


def _read_sherlock(text: str) -> ParsedExport:
    kind = _sherlock_kind(text)
    if kind == "json":
        return _sherlock_from_json(text)
    if kind == "console":
        return _sherlock_from_console(text)
    if kind == "csv":
        return _sherlock_from_csv(text)
    return _sherlock_from_txt(text)


def _sherlock_kind(text: str) -> str:
    lead = text.lstrip()
    if lead.startswith("{"):
        return "json"
    if lead.startswith("[") and not lead.startswith(("[*", "[+", "[-")):
        return "json"
    cleaned = [_strip_sgr(line) for line in text.splitlines()]
    if any(line.startswith(("[+]", "[-]", "[*]")) for line in cleaned):
        return "console"
    first = next((line for line in cleaned if line.strip()), "")
    if first.replace(" ", "") == SHERLOCK_CSV_HEADER or first.startswith("username,"):
        return "csv"
    return "txt"


def _sherlock_from_csv(text: str) -> ParsedExport:
    header, body = _csv_rows(text, "sherlock CSV")
    expected = SHERLOCK_CSV_HEADER.split(",")
    if header != expected:
        got = ",".join(header) if header else "none"
        raise IngestError(f"sherlock CSV: header must be {SHERLOCK_CSV_HEADER} (got {got})")

    records: list[dict[str, Any]] = []
    names: set[str] = set()
    allowed = set(SHERLOCK_EXISTS)
    for line_no, cells in body:
        if len(cells) != len(expected):
            raise IngestError(f"sherlock CSV: row {line_no} has extra columns")
        mapped = dict(zip(expected, cells, strict=True))
        where = f"sherlock CSV row {line_no}"
        username = _plain_cell(mapped["username"], where, "username")
        site = _plain_cell(mapped["name"], where, "name")
        url_main = _plain_cell(mapped["url_main"], where, "url_main")
        url_user = _plain_cell(mapped["url_user"], where, "url_user")
        exists = _plain_cell(mapped["exists"], where, "exists")
        http_status = _plain_cell(mapped["http_status"], where, "http_status")
        elapsed = _plain_cell(mapped["response_time_s"], where, "response_time_s")
        if username == "":
            raise IngestError(f"{where}: username is empty")
        if url_user == "":
            raise IngestError(f"{where}: url_user is empty")
        if exists not in allowed:
            raise IngestError(f"{where}: exists must be one of {', '.join(sorted(allowed))}")
        if http_status != "" and not http_status.isdigit():
            raise IngestError(f"{where}: http_status must be an integer or empty")
        if elapsed != "" and not _is_plain_number(elapsed):
            raise IngestError(f"{where}: response_time_s must be a number or empty")
        names.add(username)
        records.append(
            _record(
                source_format="csv",
                platform=site,
                subject=username,
                status=exists,
                url=url_user,
                fields={
                    "username": username,
                    "name": site,
                    "url_main": url_main,
                    "url_user": url_user,
                    "exists": exists,
                    "http_status": http_status,
                    "response_time_s": elapsed,
                },
            )
        )
    if len(names) > 1:
        raise IngestError("sherlock CSV: file contains more than one username; refusing to import")
    subject = next(iter(names), None)
    return ParsedExport(subject, "username", records)


def _sherlock_from_txt(text: str) -> ParsedExport:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise IngestError("sherlock TXT: file has no records")
    urls: list[str] = []
    declared: int | None = None
    last = len(lines) - 1
    for index, line in enumerate(lines):
        total = _SHERLOCK_TOTAL.fullmatch(line)
        if total:
            if index != last:
                raise IngestError("sherlock TXT: total line must be the last non-empty line")
            declared = int(total.group(1))
            continue
        if "://" not in line or any(char.isspace() for char in line):
            raise IngestError(f"sherlock TXT: unrecognized line {index + 1}")
        urls.append(line)
    if declared is not None and declared != len(urls):
        raise IngestError(
            f"sherlock TXT: total says {declared} websites but {len(urls)} URL lines were present"
        )
    records = [
        _record(
            source_format="txt",
            platform="",
            subject=None,
            status="Claimed",
            url=url,
            fields={"url_user": url},
        )
        for url in urls
    ]
    return ParsedExport(None, "username", records)


def _sherlock_from_console(text: str) -> ParsedExport:
    username: str | None = None
    hits = 0
    footer: int | None = None
    closed = False
    records: list[dict[str, Any]] = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        if raw.strip() == "":
            continue
        visible = _strip_sgr(raw)
        if closed:
            continue
        check = _SHERLOCK_CHECK.fullmatch(visible)
        if check:
            found = check.group(1)
            _assert_uncolored(raw, found, line_no, "username")
            if username is not None and username != found:
                raise IngestError("sherlock console: file contains more than one username")
            username = found
            continue
        hit = _SHERLOCK_HIT.fullmatch(visible)
        if hit:
            site, url = hit.group(1), hit.group(2)
            _assert_uncolored(raw, site, line_no, "site")
            _assert_uncolored(raw, url, line_no, "URL")
            records.append(
                _record(
                    source_format="console",
                    platform=site,
                    subject=None,
                    status="Claimed",
                    url=url,
                    fields={"name": site, "url_user": url},
                )
            )
            hits += 1
            continue
        if _SHERLOCK_MISS.fullmatch(visible):
            continue
        done = _SHERLOCK_DONE.fullmatch(visible)
        if done:
            footer = int(done.group(1))
            closed = True
            continue
        raise IngestError(f"sherlock console: unrecognized line {line_no}")
    if footer is not None and footer != hits:
        raise IngestError(
            f"sherlock console: footer says {footer} results but {hits} claimed lines were present"
        )
    for row in records:
        row["subject"] = username
    return ParsedExport(username, "username", records)


def _sherlock_from_json(text: str) -> ParsedExport:
    data = _load_json_document(text, "sherlock JSON")
    if _looks_like_site_manifest(data):
        raise IngestError(
            "sherlock JSON: this looks like a site manifest. "
            "Sherlock --json loads site data and does not write a results file"
        )
    rows: list[dict[str, Any]]
    if isinstance(data, list):
        rows = [
            _sherlock_json_row(item, f"sherlock JSON item {index}")
            for index, item in enumerate(data, start=1)
        ]
    elif isinstance(data, dict):
        rows = []
        for site, item in data.items():
            if not isinstance(site, str) or site == "":
                raise IngestError("sherlock JSON: site names must be non-empty strings")
            rows.append(_sherlock_json_row(item, f"sherlock JSON site {site}", site_key=site))
    else:
        raise IngestError("sherlock JSON: expected an object keyed by site or an array of CSV rows")
    names = {row["subject"] for row in rows if row["subject"]}
    if len(names) > 1:
        raise IngestError("sherlock JSON: file contains more than one username; refusing to import")
    subject = next(iter(names), None) if len(names) == 1 else None
    return ParsedExport(subject, "username", rows)


def _looks_like_site_manifest(data: object) -> bool:
    if type(data) is not dict:
        return False
    markers = ("urlMain", "errorType")
    for value in data.values():
        if type(value) is dict and any(marker in value for marker in markers):
            return True
    return False


def _sherlock_json_row(item: object, where: str, site_key: str | None = None) -> dict[str, Any]:
    if type(item) is not dict:
        _fail(f"{where}: expected an object")
    allowed = set(SHERLOCK_CSV_HEADER.split(","))
    unexpected = sorted(key for key in item if key not in allowed)
    if unexpected:
        _fail(f"{where}: unexpected keys {', '.join(unexpected)}")
    missing = [key for key in ("url_user", "exists") if key not in item]
    if missing:
        _fail(f"{where}: url_user and exists are required")
    profile_url = item["url_user"]
    exists_value = item["exists"]
    if type(profile_url) is not str or profile_url == "":
        _fail(f"{where}: url_user must be a non-empty string")
    if type(exists_value) is not str or exists_value not in SHERLOCK_EXISTS:
        _fail(f"{where}: exists must be one of {', '.join(sorted(SHERLOCK_EXISTS))}")
    account = item["username"] if "username" in item else None
    if account is not None and (type(account) is not str or account == ""):
        _fail(f"{where}: username must be a non-empty string")
    fallback_name = site_key if site_key is not None else ""
    site_label = item["name"] if "name" in item else fallback_name
    if type(site_label) is not str:
        _fail(f"{where}: name must be a string")
    if site_key is not None and "name" in item and site_label != site_key:
        _fail(f"{where}: name does not match the site key")
    homepage = item["url_main"] if "url_main" in item else ""
    if type(homepage) is not str:
        _fail(f"{where}: url_main must be a string")
    status_code = item["http_status"] if "http_status" in item else ""
    if not _json_http_status_ok(status_code):
        _fail(f"{where}: http_status must be an integer, a digit string, or empty")
    elapsed = item["response_time_s"] if "response_time_s" in item else ""
    if not _json_elapsed_ok(elapsed):
        _fail(f"{where}: response_time_s must be a number or empty")
    platform = site_key if site_key is not None else site_label
    stored_fields = {}
    stored_fields["username"] = account
    stored_fields["name"] = site_label
    stored_fields["url_main"] = homepage
    stored_fields["url_user"] = profile_url
    stored_fields["exists"] = exists_value
    stored_fields["http_status"] = status_code
    stored_fields["response_time_s"] = elapsed
    return _record(
        source_format="json",
        platform=platform,
        subject=account,
        status=exists_value,
        url=profile_url,
        fields=stored_fields,
    )


def _read_maigret(text: str) -> ParsedExport:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        return _maigret_from_ndjson(text, exc)
    except RecursionError as exc:
        raise IngestError("maigret JSON: nesting exceeds the parser limit") from exc

    if isinstance(document, list):
        raise IngestError("maigret JSON: expected a simple object or ndjson lines, not an array")
    if isinstance(document, dict) and _maigret_is_hit(document):
        hit = _maigret_hit(document, "maigret ndjson line 1", need_sitename=True, site_key=None)
        return _finish_maigret([hit], "ndjson")
    if isinstance(document, dict) and _maigret_is_simple(document):
        hits = []
        for site, value in document.items():
            if not isinstance(site, str) or site == "":
                raise IngestError("maigret simple JSON: site names must be non-empty strings")
            hits.append(_maigret_hit(value, f"maigret simple JSON site {site}", need_sitename=False, site_key=site))
        return _finish_maigret(hits, "simple")
    raise IngestError("maigret JSON: not a simple report or an ndjson record")


def _maigret_from_ndjson(text: str, first_error: json.JSONDecodeError) -> ParsedExport:
    lines = text.splitlines()
    if not any(line.strip() for line in lines):
        raise IngestError(f"maigret JSON: {first_error.msg}") from first_error
    hits: list[dict[str, Any]] = []
    for line_no, line in enumerate(lines, start=1):
        if line.strip() == "":
            raise IngestError(f"maigret ndjson line {line_no}: blank lines are not part of the format")
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise IngestError(
                f"maigret report is neither simple JSON ({first_error.msg}) nor ndjson (line {line_no}: {exc.msg})"
            ) from exc
        except RecursionError as exc:
            raise IngestError(f"maigret ndjson line {line_no}: nesting exceeds the parser limit") from exc
        hits.append(_maigret_hit(obj, f"maigret ndjson line {line_no}", need_sitename=True, site_key=None))
    return _finish_maigret(hits, "ndjson")


def _maigret_is_hit(value: object) -> bool:
    if type(value) is not dict:
        return False
    profile = value.get("url_user")
    status_block = value.get("status")
    return type(profile) is str and type(status_block) is dict


def _maigret_is_simple(document: dict[str, Any]) -> bool:
    if _maigret_is_hit(document):
        return False
    return all(type(value) is dict for value in document.values())


def _require_claimed_status(status: dict[str, Any], profile_url: str, where: str) -> None:
    if status.get("status") != "Claimed":
        _fail(f"{where}: status.status must be Claimed (Maigret JSON reports omit the rest)")
    if "url" not in status:
        return
    claimed_url = status["url"]
    if type(claimed_url) is not str:
        _fail(f"{where}: status.url must be a string")
    if claimed_url != profile_url:
        _fail(f"{where}: status.url does not match url_user")


def _maigret_hit(
    obj: object,
    where: str,
    *,
    need_sitename: bool,
    site_key: str | None,
) -> dict[str, Any]:
    if not _maigret_is_hit(obj) or type(obj) is not dict:
        _fail(f"{where}: each site needs string url_user and object status")
    profile_url = obj["url_user"]
    status_block = obj["status"]
    if profile_url == "":
        _fail(f"{where}: url_user is empty")

    account = obj.get("username")
    if type(account) is not str or account == "":
        _fail(f"{where}: username must be a non-empty string")
    _require_claimed_status(status_block, profile_url, where)

    site_token = obj.get("sitename")
    if need_sitename:
        if type(site_token) is not str or site_token == "":
            _fail(f"{where}: ndjson records must include sitename")
    elif site_token is not None and site_token != site_key:
        _fail(f"{where}: sitename does not match the site key")

    status_site = status_block.get("site_name")
    if status_site is not None and type(status_site) is not str:
        _fail(f"{where}: status.site_name must be a string")
    if site_key is not None and type(status_site) is str and status_site != site_key:
        _fail(f"{where}: status.site_name does not match the site key")

    homepage = obj.get("url_main")
    if homepage is not None and type(homepage) is not str:
        _fail(f"{where}: url_main must be a string")

    status_code = obj.get("http_status")
    numeric_status = type(status_code) is int and type(status_code) is not bool
    if status_code not in (None, "") and not numeric_status:
        _fail(f"{where}: http_status must be an integer or empty")

    identifiers = status_block.get("ids")
    if identifiers is None:
        identifiers = {}
    if type(identifiers) is not dict:
        _fail(f"{where}: status.ids must be an object")
    labels = status_block.get("tags")
    if labels is None:
        labels = []
    if type(labels) is not list or any(type(tag) is not str for tag in labels):
        _fail(f"{where}: status.tags must be a list of strings")

    platform = site_token if type(site_token) is str and site_token else site_key
    if not platform and type(status_site) is str:
        platform = status_site
    stored_sitename = site_token if type(site_token) is str else site_key
    stored_fields = {}
    stored_fields["username"] = account
    stored_fields["sitename"] = stored_sitename
    stored_fields["site_name"] = status_site if type(status_site) is str else None
    stored_fields["url_user"] = profile_url
    stored_fields["url_main"] = homepage
    stored_fields["http_status"] = status_code
    stored_fields["ids"] = identifiers
    stored_fields["tags"] = labels
    return _record(
        source_format="ndjson" if need_sitename else "simple",
        platform=platform or "",
        subject=account,
        status="Claimed",
        url=profile_url,
        fields=stored_fields,
    )


def _finish_maigret(records: list[dict[str, Any]], source_format: str) -> ParsedExport:
    for row in records:
        row["source_format"] = source_format
    names = {row["subject"] for row in records}
    if len(names) > 1:
        raise IngestError("maigret report contains more than one username; refusing to import")
    subject = next(iter(names), None)
    return ParsedExport(subject, "username", records)


def _read_holehe(text: str, filename: str) -> ParsedExport:
    header, body = _csv_rows(text, "holehe CSV")
    joined = ",".join(header)
    if joined == HOLEHE_STANDARD_HEADER:
        flag_names = ("frequent_rate_limit", "rateLimit", "exists")
        error_layout = False
    elif joined == HOLEHE_ERROR_HEADER:
        flag_names = ("rateLimit", "error", "exists")
        error_layout = True
    else:
        raise IngestError(
            "holehe CSV: header must be the standard module columns "
            f"({HOLEHE_STANDARD_HEADER}) or the error-row columns ({HOLEHE_ERROR_HEADER})"
        )

    records: list[dict[str, Any]] = []
    width = len(header)
    for line_no, cells in body:
        if len(cells) != width:
            raise IngestError(f"holehe CSV: row {line_no} has extra columns")
        mapped = dict(zip(header, cells, strict=True))
        where = f"holehe CSV row {line_no}"
        name = _plain_cell(mapped["name"], where, "name")
        domain = _plain_cell(mapped["domain"], where, "domain")
        if name == "" or domain == "":
            raise IngestError(f"{where}: name and domain are required")
        flags = {column: _true_false(mapped[column], where, column) for column in flag_names}
        recovery = _plain_cell(mapped["emailrecovery"], where, "emailrecovery")
        phone = _plain_cell(mapped["phoneNumber"], where, "phoneNumber")
        others = _plain_cell(mapped["others"], where, "others")
        method = "" if error_layout else _plain_cell(mapped["method"], where, "method")
        claimed = flags["exists"]
        records.append(
            _record(
                source_format="csv",
                platform=name,
                subject=None,
                status="Claimed" if claimed else "Available",
                url=None,
                fields={
                    "name": name,
                    "domain": domain,
                    "method": method,
                    "frequent_rate_limit": flags.get("frequent_rate_limit"),
                    "rateLimit": flags["rateLimit"],
                    "exists": claimed,
                    "error": flags.get("error"),
                    "emailrecovery": recovery,
                    "phoneNumber": phone,
                    "others": others,
                },
            )
        )
    subject = _email_from_holehe_name(filename)
    for row in records:
        row["subject"] = subject
    return ParsedExport(subject, "email", records)


def _email_from_holehe_name(filename: str) -> str | None:
    matched = _HOLEHE_FILE.fullmatch(filename)
    if matched is None:
        return None
    email = matched.group(2)
    if email.count("@") != 1:
        return None
    if "/" in email or "\\" in email or any(char.isspace() for char in email):
        return None
    return email


def _csv_rows(text: str, label: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        rows = list(reader)
    except csv.Error as exc:
        raise IngestError(f"{label}: {exc}") from exc
    if not rows:
        raise IngestError(f"{label}: header must be present")
    header = rows[0]
    body = [(index, row) for index, row in enumerate(rows[1:], start=2)]
    return header, body


def _plain_cell(value: str, where: str, key: str) -> str:
    if "\x00" in value:
        raise IngestError(f"{where}: {key} contains a NUL byte")
    return value


def _true_false(value: str, where: str, key: str) -> bool:
    text = _plain_cell(value, where, key)
    if text == "True":
        return True
    if text == "False":
        return False
    raise IngestError(f"{where}: {key} must be True or False")


def _load_json_document(text: str, label: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise IngestError(f"{label}: {exc.msg} at line {exc.lineno}") from exc
    except RecursionError as exc:
        raise IngestError(f"{label}: nesting exceeds the parser limit") from exc


def _record(
    *,
    source_format: str,
    platform: str,
    subject: str | None,
    status: str,
    url: str | None,
    fields: dict[str, Any],
) -> dict[str, Any]:
    return {
        "source_format": source_format,
        "platform": platform,
        "subject": subject,
        "status": status,
        "url": url,
        "fields": fields,
    }


def _strip_sgr(text: str) -> str:
    return _SGR.sub("", text)


def _assert_uncolored(raw: str, token: str, line_no: int, label: str) -> None:
    if token not in raw:
        raise IngestError(f"sherlock console line {line_no}: {label} was altered by color codes")


def _is_plain_number(text: str) -> bool:
    try:
        number = float(text)
    except ValueError:
        return False
    return number == number and number not in (float("inf"), float("-inf"))


def _json_http_status_ok(value: object) -> bool:
    if value == "":
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, str) and value.isdigit()


def _json_elapsed_ok(value: object) -> bool:
    if value == "":
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == value and value not in (float("inf"), float("-inf"))
    return isinstance(value, str) and _is_plain_number(value)
