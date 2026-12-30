# Ghost 1.0 architecture

Ghost 1.0 is a new implementation of the public contract in `docs/behavioral-spec.md`. It is not a wrap, move, or rename of the current `ghost/` tree. During the rewrite the new code lives in package `ghost1/`. The last cutover PR deletes `ghost/` and installs `ghost1` as the `ghost` import package so `python -m ghost`, `python -m ghost.backend.server`, and the `ghost` console script keep working.

This design names data shapes first, then the composition root, then module boundaries. Laziness Protocol applies here: one typed model, one store, one collector protocol, no plugin framework, no process globals.

## 1. Data shapes

All shapes are frozen or explicitly mutable dataclasses / typed dicts. Parse raw CLI, HTTP, JSON, CSV, and env values into these types at the boundary. Interior code does not re-validate strings.

### 1.1 Identity and policy

```text
CaseId          non-empty string; safe ids are one path component
Target          non-empty string as the user typed it
InputType       username | email | phone | domain | image | name | auto
Scope           string recorded on the case and in report provenance
AuthorizedUse   bool; CLI acknowledgement, API policy bit
```

`CaseId` safety is a pure function: reject bool, empty, `.`, `..`, `/`, `\`, NUL, and any value whose `Path(name).name` is not itself. Integers are accepted at import and stored as decimal text.

### 1.2 Case

```text
CaseSummary
  id, target, input_type, scope, authorized_use,
  status, started_at, completed_at, risk_score, summary

Case
  CaseSummary fields
  created_at
  errors: list[str]
  findings: dict[module_name, Finding]
  entities: list[Entity]
  relationships: list[Relationship]

Finding
  module-specific JSON object already parsed; ingest findings use IngestFinding

IngestFinding
  records: list[IngestRecord]

IngestRecord
  source_format, platform, subject, status, url, fields, tool, source_name
  provenance: IngestProvenance

IngestProvenance
  tool, tool_version, ingested_at, source_sha256, url
  # key order frozen: those five names

Entity
  id, investigation_id, entity_type, value, platform, confidence, metadata

Relationship
  id, investigation_id, source_entity_id, target_entity_id,
  relationship_type, evidence, confidence

Graph
  nodes: [{id, label, type, platform, confidence}]
  links: [{source, target, type, confidence}]
```

`Case` is the SQLite round-trip shape (`show --json`, export, API detail). It does not include `correlations`, `ai_analysis`, or report `provenance`. Those exist on `InvestigationResult` and on JSON reports.

### 1.3 Investigation run

```text
InvestigationRequest
  target, input_type, modules: list[str] | None,
  scope, authorized_use, use_ai: bool

InvestigationResult
  id, target, input_type, scope, authorized_use,
  started_at, completed_at, status,
  findings, correlations, ai_analysis, summary, risk_score, errors

Correlations
  identities, connections, timeline, locations, ai_insights

ReportProvenance
  generated_at, target, input_type, investigation_id, scope, authorized_use,
  modules_run, module_count, source_urls, source_url_count,
  module_errors, global_errors
```

CLI `investigate` produces an `InvestigationResult`, writes a report, and does not call the store. API `investigate` writes a running `Case`, then replaces it with the completed result mapped onto stored `Case` fields.

### 1.4 Runtime configuration and layout

```text
Layout
  home, data_dir, investigations_dir, database_path
  source: DATABASE_URL | GHOST_HOME | platformdirs

Config
  openai_api_key, openai_model
  hibp_api_key, shodan_api_key, google_api_key, google_cx,
  twitter_bearer_token, ipinfo_token, hunter_api_key, fullcontact_api_key
  host, port, debug, secret_key, api_token
  database_url
  rate_limit_requests, rate_limit_period
  enabled_modules, experimental_modules
  request_timeout, max_concurrent_requests, user_agent

DoctorCheck
  name, ok, detail, severity  # error | warn

DoctorReport
  ok, error_count, warning_count, checks
```

`Config` and `Layout` are values. They are constructed by the composition root from an explicit environ mapping. No module reads `os.environ` after construction except doctor’s exposure gates, which must distinguish unset `GHOST_HOST` from a Config default.

### 1.5 Collector contract

```text
CollectorResult = dict[str, JSON value]   # module finding object

Collector.collect(target: str, input_type: str) -> CollectorResult
```

Every collector receives `Config` (timeouts, user agent, optional keys) and an HTTP/DNS/filesystem port. Collectors return findings only. They do not open SQLite, write reports, or read process globals.

Registered names: `username`, `email`, `phone`, `domain`, `image`, `geolocation`, `social`, `darkweb`. Experimental set: `{social, darkweb}`.

## 2. Candidate designs considered

### Candidate A — Ports and adapters

A domain kernel with explicit ports (`CaseStore`, `Collector`, `Clock`, `HttpClient`, `ReportSink`) and adapters for SQLite, aiohttp, Flask, and Click. Application services sit behind those ports.

This isolates I/O well. It also adds a port type and adapter for every collaborator in a single-user local tool whose public surface is already a CLI and five HTTP routes. The extra layering does not change user-visible behavior and makes the five-PR rewrite larger than the product.

### Candidate B — Small typed kernel with constructor injection (chosen)

One composition root builds `Config`, `Layout`, `Store`, collector registry, reporter, and doctor from an environ mapping. CLI and API are thin parsers that call application functions. Collectors share one protocol. SQLite is the only store.

This keeps the rewrite small, removes import-time `prepare_storage` and module-level `config` / `DB_PATH`, and still makes dependencies obvious. Tests construct a runtime with a temp home and fake collectors.

Candidate B is the 1.0 design.

## 3. Package tree

New implementation (rewrite PRs):

```text
ghost1/
  __init__.py              # version 1.0.0.dev during rewrite
  __main__.py              # python -m ghost1  (dev entry; cutover adds python -m ghost)
  runtime.py               # composition root: build_runtime(environ) -> Runtime
  domain.py                # shapes in §1
  config.py                # parse environ + optional dotenv; no I/O side effects
  paths.py                 # resolve Layout, modes, legacy copy, case-id safety
  store.py                 # SQLite schema v2, migrations, CRUD, graph extract
  ingest.py                # local Sherlock / Maigret / Holehe parsers
  investigate.py           # routing, collector fan-out, correlate, analyze, summarize
  collectors/
    protocol.py
    username.py email.py phone.py domain.py image.py
    geolocation.py social.py darkweb.py
  analyze.py               # heuristic + optional OpenAI
  report.py                # json / html / markdown / pdf + provenance
  doctor.py
  cli.py
  api.py                   # Flask app factory
  backend/
    server.py              # python -m ghost1.backend.server during rewrite
templates/report.html      # existing shipped template, loaded by path
```

Cutover installs this tree as `ghost/` so public module paths stay `ghost.backend.server` and `ghost.ui` is not required. The console script becomes `ghost.cli:main`. Old `ghost/core`, `ghost/modules`, `ghost/ai`, `ghost/ui`, and `ghost/backend/db.py` are deleted in that same last PR.

Until cutover, `ghost/` stays untouched and remains the default `python -m ghost`. `ghost1` is independently runnable.

## 4. Composition root and no globals

`build_runtime(environ, *, cwd) -> Runtime`:

1. Load dotenv without overriding `environ` (document the search path; prefer cwd `.env`, then do not invent extra files).
2. Parse `Config` and resolve `Layout`. Unsupported `DATABASE_URL` raises a typed `ConfigError`.
3. `prepare_storage(layout)` creates private directories and optionally copies a legacy database.
4. Open `Store(layout.database_path)`.
5. Build collector instances with `Config` and I/O ports.
6. Return `Runtime(config, layout, store, collectors, reporter, doctor)`.

Forbidden:

- import-time `prepare_storage()`
- module-level `config = Config()`
- module-level `DB_PATH`
- mutating a global OpenAI key to implement `--no-ai` (`use_ai` is a request field)

CLI `main()` and API `create_app(runtime)` are the only process entrypoints. Tests pass a temp environ.

## 5. Parse at boundaries

| Boundary | Raw input | Parsed type | Failure |
|---|---|---|---|
| CLI argv | Click values | command + flags | Click usage error |
| Case JSON file | bytes | `Case` import payload | clean CLI error, nothing written |
| Ingest file | capped bytes | `list[IngestRecord]` | `IngestError`, nothing written |
| API JSON | request body | `InvestigationRequest` | 400 JSON error |
| API headers | token headers | token string | 401 |
| Environ | mapping | `Config` + `Layout` | `ConfigError` |
| SQLite rows | SQL | `Case` / `CaseSummary` | store error |

Interior functions take typed values. Collectors may still return free-form finding dicts because those objects are source-shaped and already part of the public case file.

## 6. Storage

`Store` owns one SQLite path.

- `init()` creates schema v2 if needed and applies the v1→v2 column migration (`scope`, `authorized_use`).
- `save_case(payload)` writes investigation + findings and rebuilds entities/relationships with the current extraction rules.
- `attach_ingest(case_id, records)` replaces only the ingest finding and ingest-tagged entities, in one transaction.
- `get`, `list`, `graph`, `delete` match the behavioral spec.
- Connections use WAL, foreign keys, busy timeout, and `0600` file mode.

Existing v2 databases load as-is. A copied `ghost.db` plus WAL/SHM loads in another home. Correlations and report provenance stay off the stored case, matching current export/show.

Import validation requires `completed_at` to be present (value may be null). Missing key is a clean import error.

## 7. Investigation pipeline

```text
parse request
  -> detect input type if auto
  -> select collectors (explicit list or default routing minus experimental)
  -> run collectors concurrently; isolate failures into findings[name].error
  -> correlate (heuristic; optional OpenAI insights)
  -> analyze (heuristic if use_ai is false or no key)
  -> summarize
  -> InvestigationResult
```

Default routing and experimental opt-in stay as specified. Unknown module names are ignored on the CLI (current behavior). The API accepts a JSON list of names.

`--no-ai` sets `use_ai=false` on the request. It does not mutate `Config`.

## 8. Collectors

Each collector keeps its current data sources and finding keys. Shared rules:

- timeout and concurrency come from `Config`
- User-Agent comes from `Config`
- optional API keys gate optional sources
- network, DNS, WHOIS, and filesystem errors become finding-level errors or empty optional sections, matching current soft-fail behavior
- tests inject a fake HTTP port; no live network in unit tests

Sherlock remains an optional local binary invoked only by the username collector.

## 9. Reports

`Reporter.generate(result_or_case, format, output_path)`:

- default path uses `Layout.investigations_dir / safe_id / report.ext`
- JSON adds `ReportProvenance`
- HTML loads `templates/report.html` with autoescape; fallback template if missing
- Markdown escapes untrusted fields
- PDF writes sibling HTML then WeasyPrint, or returns HTML if WeasyPrint is absent
- only `http`/`https` URLs become links

## 10. API

`create_app(runtime)` builds Flask. No module-level `app` that opens the database at import.

Auth, CORS, rate limit, health, and the five routes match the behavioral spec. The running-investigation map and rate-limit buckets live on the app object, not on a module global.

`python -m ghost.backend.server` (after cutover) calls `validate_runtime`, then `app.run(host, port, debug)`.

API investigations persist. CLI investigations do not.

## 11. Doctor

Doctor receives `Runtime` (or config+layout+store) and live environ. Exposure gates read the live environ so unset `GHOST_HOST` stays distinct from the Flask default. JSON summary shape stays `{ok, error_count, warning_count, checks}`.

## 12. Security defaults that the design must keep

- Loopback Flask bind by default
- No insecure secret default
- API token required for case routes; health public
- CORS allow-list of localhost origins
- Rate limit on `/api/*` except health
- Private home and database modes
- Case-id path containment
- Ingest size cap and transactional write
- HTML/Markdown escaping of imported fields
- Experimental collectors off by default
- API `authorized_use is True`
- No new collectors or sources

## 13. What 1.0 deliberately does not add

- PostgreSQL adapter
- Dashboard HTML
- Persisting correlations / AI / report provenance into SQLite (current store does not)
- Plugin discovery
- Background job queue beyond the current API thread
- New OSINT modules

## 14. Testing stance

- Public CLI/API tests drive `python -m ghost` and HTTP, as the parity suite does.
- Collector tests mock HTTP/DNS/subprocess.
- Store tests use temp SQLite files, including a v1 fixture and a copied WAL database.
- Existing tests that assert user-visible behavior stay expressible against the public CLI and API after cutover. Tests that import private helpers are rewritten to the new package or to the public surface.
