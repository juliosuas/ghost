"""Flask app factory for the Ghost 1.0 HTTP API.

``create_app(runtime)`` builds the application. Importing this module does not
open SQLite or prepare storage. Auth, CORS, rate limiting, and the five public
routes follow the behavioral spec. Running-investigation state and rate-limit
buckets live on the app, not in module globals.
"""

from __future__ import annotations

import hmac
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from flask import Flask, abort, jsonify, request
from flask_cors import CORS

from ghost1.domain import InvestigationRequest
from ghost1.investigate import investigate, utc_now
from ghost1.runtime import Runtime

_PUBLIC_API_PATHS = frozenset({"/api/health"})
_TARGET_FIELDS = ("email", "username", "name", "phone")
_AUTHORIZED_USE_ERROR = "authorized_use must be true for API investigations"
_AUTHORIZED_USE_DETAIL = "Only run Ghost for authorized security research, journalism, law enforcement, or self-audits."
_MISSING_TARGET_ERROR = "Provide at least one of: target, name, email, phone, username"
_MODULES_ERROR = "modules must be a list of collector names"
_DEFAULT_SCOPE = "authorized API investigation"
_DEFAULT_LIST_LIMIT = 50
_DEFAULT_LIST_OFFSET = 0


@dataclass
class _ApiState:
    """Per-app mutable state. Tests construct a fresh app instead of resetting globals."""

    runtime: Runtime
    running: dict[str, threading.Thread] = field(default_factory=dict)
    running_lock: threading.Lock = field(default_factory=threading.Lock)
    rate_hits: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    rate_lock: threading.Lock = field(default_factory=threading.Lock)


def _cors_origins(port: int) -> list[str]:
    origins = [
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
        "http://127.0.0.1:5000",
        "http://localhost:5000",
    ]
    return list(dict.fromkeys(origins))


def _extract_api_token() -> str:
    authorization = request.headers.get("Authorization", "")
    scheme, _, remainder = authorization.partition(" ")
    if scheme.lower() == "bearer" and remainder.strip():
        return remainder.strip()
    return (request.headers.get("X-Ghost-Token") or "").strip()


def _tokens_match(provided: str, expected: str) -> bool:
    if not provided or not expected:
        return False
    try:
        provided_bytes = provided.encode("utf-8")
        expected_bytes = expected.encode("utf-8")
    except (UnicodeEncodeError, UnicodeError):
        return False
    return hmac.compare_digest(provided_bytes, expected_bytes)


def _client_key() -> str:
    return request.remote_addr or "unknown"


def _int_query(name: str, default: int) -> int:
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _json_body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def _parse_target(data: dict[str, Any]) -> tuple[str, str]:
    raw_target = data.get("target", "")
    target = raw_target.strip() if isinstance(raw_target, str) else (str(raw_target).strip() if raw_target else "")
    input_type = data.get("input_type", "auto")
    if not isinstance(input_type, str) or not input_type.strip():
        input_type = "auto"
    else:
        input_type = input_type.strip()

    if not target:
        for field_name in _TARGET_FIELDS:
            value = data.get(field_name)
            if isinstance(value, str) and value.strip():
                target = value.strip()
                if input_type == "auto":
                    input_type = field_name
                break
            if value and not isinstance(value, str):
                target = str(value).strip()
                if target and input_type == "auto":
                    input_type = field_name
                if target:
                    break
    return target, input_type


def _parse_modules(data: dict[str, Any]) -> tuple[list[str] | None, str | None]:
    if "modules" not in data or data.get("modules") is None:
        return None, None
    modules = data.get("modules")
    if not isinstance(modules, list):
        return None, _MODULES_ERROR
    if not modules:
        return None, None
    names: list[str] = []
    for item in modules:
        if not isinstance(item, str):
            return None, _MODULES_ERROR
        names.append(item)
    return names, None


def _running_payload(
    *,
    case_id: str,
    target: str,
    input_type: str,
    scope: str,
    started_at: str,
) -> dict[str, Any]:
    return {
        "id": case_id,
        "target": target,
        "input_type": input_type,
        "scope": scope,
        "authorized_use": True,
        "status": "running",
        "started_at": started_at,
        "completed_at": None,
        "summary": "",
        "risk_score": 0.0,
        "errors": [],
        "findings": {},
    }


def create_app(runtime: Runtime) -> Flask:
    """Build a Flask app bound to ``runtime``. Does not bind a port."""
    app = Flask(__name__)
    if runtime.config.secret_key:
        app.secret_key = runtime.config.secret_key

    CORS(app, origins=_cors_origins(runtime.config.port), supports_credentials=False)

    runtime.store.init()
    state = _ApiState(runtime=runtime)
    app.extensions["ghost_api"] = state

    def _enforce_rate_limit() -> tuple[Any, int] | None:
        limit = max(1, int(runtime.config.rate_limit_requests))
        period = max(1, int(runtime.config.rate_limit_period))
        now = time.monotonic()
        key = _client_key()
        with state.rate_lock:
            window = [stamp for stamp in state.rate_hits[key] if now - stamp < period]
            if len(window) >= limit:
                state.rate_hits[key] = window
                return jsonify({"error": "rate limit exceeded"}), 429
            window.append(now)
            state.rate_hits[key] = window
        return None

    @app.before_request
    def _protect_api() -> tuple[Any, int] | None:
        if not request.path.startswith("/api/"):
            return None
        if request.method == "OPTIONS":
            return None
        if request.path in _PUBLIC_API_PATHS:
            return None

        limited = _enforce_rate_limit()
        if limited is not None:
            return limited

        expected = (runtime.config.api_token or "").strip()
        provided = _extract_api_token()
        if not expected or not _tokens_match(provided, expected):
            return jsonify({"error": "unauthorized"}), 401
        return None

    @app.get("/api/health")
    def health() -> Any:
        return jsonify({"status": "ok"})

    @app.post("/api/investigate")
    def start_investigation() -> Any:
        data = _json_body()
        target, input_type = _parse_target(data)
        if not target:
            return jsonify({"error": _MISSING_TARGET_ERROR}), 400

        if data.get("authorized_use") is not True:
            return jsonify({"error": _AUTHORIZED_USE_ERROR, "detail": _AUTHORIZED_USE_DETAIL}), 400

        modules, modules_error = _parse_modules(data)
        if modules_error is not None:
            return jsonify({"error": modules_error}), 400

        scope_raw = data.get("scope", _DEFAULT_SCOPE)
        scope = scope_raw if isinstance(scope_raw, str) and scope_raw else _DEFAULT_SCOPE

        case_id = str(uuid.uuid4())
        started_at = utc_now()
        runtime.store.save_case(
            _running_payload(
                case_id=case_id,
                target=target,
                input_type=input_type,
                scope=scope,
                started_at=started_at,
            )
        )

        investigation_request = InvestigationRequest(
            target=target,
            input_type=input_type,
            modules=modules,
            scope=scope,
            authorized_use=True,
            use_ai=True,
        )

        def _run() -> None:
            try:
                result = investigate(
                    investigation_request,
                    runtime.collectors,
                    runtime.config,
                    investigation_id=case_id,
                )
                payload = result.to_dict()
                payload["id"] = case_id
                runtime.store.save_case(payload)
            except Exception as exc:
                runtime.store.save_case(
                    {
                        "id": case_id,
                        "target": target,
                        "input_type": input_type,
                        "scope": scope,
                        "authorized_use": True,
                        "status": "error",
                        "started_at": started_at,
                        "completed_at": utc_now(),
                        "summary": "",
                        "risk_score": 0.0,
                        "errors": [str(exc)],
                        "findings": {},
                    }
                )
            finally:
                with state.running_lock:
                    state.running.pop(case_id, None)

        worker = threading.Thread(target=_run, daemon=True, name=f"ghost-investigate-{case_id}")
        with state.running_lock:
            state.running[case_id] = worker
        worker.start()
        return jsonify({"id": case_id, "status": "running", "target": target}), 202

    @app.get("/api/investigations")
    def list_investigations() -> Any:
        limit = _int_query("limit", _DEFAULT_LIST_LIMIT)
        offset = _int_query("offset", _DEFAULT_LIST_OFFSET)
        rows = runtime.store.list(limit=limit, offset=offset)
        return jsonify([row.to_dict() for row in rows])

    def _overlay_running(case_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with state.running_lock:
            worker = state.running.get(case_id)
        if worker is not None and worker.is_alive():
            payload["status"] = "running"
        return payload

    @app.get("/api/investigation/<investigation_id>")
    def get_investigation(investigation_id: str) -> Any:
        case = runtime.store.get(investigation_id)
        if case is None:
            abort(404)
        return jsonify(_overlay_running(investigation_id, case.to_dict()))

    @app.get("/api/investigation/<investigation_id>/graph")
    def get_investigation_graph(investigation_id: str) -> Any:
        graph = runtime.store.graph(investigation_id)
        if graph is None:
            abort(404)
        return jsonify(graph.to_dict())

    return app
