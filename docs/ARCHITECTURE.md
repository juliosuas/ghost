# Architecture

Ghost 1.0.0 is a local case-file tool. One investigation is one `Case`. Collectors write findings onto that case. SQLite stores the case. Reports add a frozen provenance block. The CLI and the Flask API share the same store. They do not share the same entry path.

## Package layout

```
ghost/
  __init__.py          package metadata
  __main__.py          python -m ghost
  core/
    models.py          Case, CaseFileError, import validation
    investigator.py    GhostInvestigator, Investigation, module routing
    config.py          Config; ensure_storage on first use
    paths.py           GHOST_HOME, DATABASE_URL, legacy database copy
    ingest.py          local Sherlock, Maigret, and Holehe parsers
    correlator.py      identities, connections, timeline, locations
    report_generator.py HTML, JSON, Markdown, PDF reports and provenance
    doctor.py          local readiness checks
  modules/             collectors (see docs/modules/)
  ai/                  optional OpenAI analysis; heuristic fallback
  ui/cli.py            Rich CLI
  backend/
    db.py              SQLite case store, schema version 2
    server.py          Flask REST API
templates/             HTML report template
examples/              synthetic sample case and report snippet
tests/                 pytest suite; synthetic fixtures only
```

Writable data lives outside the installed package. The default home is `platformdirs.user_data_dir("ghost")`. `GHOST_HOME` overrides that home. The default database file is `<home>/data/ghost.db`. Reports default to `<home>/investigations/<case-id>/`. `DATABASE_URL` overrides only the database file. Relative SQLite paths resolve under `<home>/data/`.

## Case model

`ghost.core.models.Case` is the typed case file. Required import keys are `id`, `target`, `input_type`, `status`, `started_at`, and `completed_at`. Optional fields are `scope`, `authorized_use`, `summary`, `risk_score`, `errors`, `findings`, `correlations`, and `ai_analysis`.

`Case.from_mapping` is the only parser for a portable Ghost case file. Extra keys are allowed. Integer ids are allowed. `completed_at` may be null. Nested collections that storage walks must have the types storage already assumes: `findings` is an object of objects, each `profiles` list is a list of objects, `findings.email.breaches.breaches` is a list of objects, and `correlations.identities` and `correlations.locations` are lists of objects.

A case id must be a single file name. Path separators, `.`, and `..` are rejected because the id becomes a report directory name and the default export file name `ghost-case-<id>.json`.

`Case.to_dict` is the portable mapping. `Investigation.to_dict` in `ghost.core.investigator` serializes through `Case`. The Python API keeps the `Investigation` name. JSON files and SQLite rows stay dicts at the edges.

`CaseFileError` means the file cannot be stored. Import writes nothing in that case.

## Lazy storage

Importing `ghost.core.config` does not create directories, open SQLite, or copy a legacy database. `ensure_storage()` calls `prepare_storage()` on first use and caches the layout. `reset_storage_cache()` drops that cache. Tests call it after changing `GHOST_HOME`.

The CLI calls `ensure_storage()` and `init_db()` for every subcommand except `doctor`. `doctor` still opens the database through `resolve_database_path`, which also calls `ensure_storage()`. Loading `ghost.backend.server` calls `ensure_storage()` and `init_db()` so the API can serve cases.

`prepare_storage()` creates the home, `data/`, and `investigations/` at mode `0700`. The database file is mode `0600`. When the destination database is missing and `DATABASE_URL` is unset, Ghost copies a legacy in-package `ghost/data/ghost.db` with the SQLite backup API. The original file stays in place.

Accessing `ghost.core.config.DATA_DIR` or `INVESTIGATIONS_DIR` also prepares storage, because those names resolve through the current layout.

## SQLite schema v2

`ghost.backend.db.SCHEMA_VERSION` is `2`. `init_db()` creates tables if they are missing, adds `scope` and `authorized_use` on `investigations` when those columns are absent, and records version `2` in `schema_migrations`.

| Table | Role |
|---|---|
| `investigations` | One row per case: id, target, input type, scope, authorization, status, timestamps, summary, risk score, errors JSON |
| `findings` | One JSON payload per module name, including `ingest` |
| `entities` | Graph nodes extracted from the target, profiles, email, breaches, identities, locations, and claimed ingest records |
| `relationships` | Graph edges such as `has_profile`, `has_email`, `breached_in`, and `has_account` |
| `schema_migrations` | Applied schema versions |

Foreign keys are on. Deletes cascade from `investigations` to findings, entities, and relationships. Connections use WAL and a busy timeout. Non-SQLite `DATABASE_URL` schemes fail instead of falling back.

`save_investigation` replaces the case row, rewrites that case's findings, and rebuilds entities and relationships. `save_ingest_into_investigation` replaces only the ingest finding and ingest-tagged entities. `get_investigation` returns the case plus `entities` and `relationships`. `get_graph_data` returns D3-style `nodes` and `links`.

Existing 0.1.0 SQLite files open in place. `init_db()` is additive. It does not require a dump and reload.

## CLI and API boundaries

The supported CLI entrypoints are `python -m ghost` and the `ghost` console script. Both call `ghost.ui.cli.main`.

| Command | What it does |
|---|---|
| `investigate` | Runs collectors, writes a report file, does not insert the SQLite case |
| `import` | Parses a JSON case through `Case.from_mapping` and saves it |
| `export` / `list` / `show` / `delete` | Read or remove stored cases |
| `ingest` | Parses a local Sherlock, Maigret, or Holehe file; no network |
| `doctor` | Readiness checks; fails closed on insecure API defaults |

`investigate` needs `--authorized` only as case metadata. It does not start Flask. `GHOST_SECRET_KEY` and `GHOST_API_TOKEN` gate the API, not CLI-only case work.

The Flask API starts with `python -m ghost.backend.server`. It binds `127.0.0.1` by default. Startup refuses a missing or placeholder `GHOST_SECRET_KEY` outside debug, and refuses an empty `GHOST_API_TOKEN`. `/api/health` is unauthenticated. Other `/api/*` routes need `Authorization: Bearer <token>` or `X-Ghost-Token`. `POST /api/investigate` also requires `authorized_use: true` as case-file policy. CORS allows localhost origins only.

The API writes cases to SQLite as investigations run. The CLI `investigate` path writes a report; `import` is what stores that report as a case. Dashboard HTML is not shipped.

Default collector routing uses `Config.enabled_modules`: `username`, `email`, `phone`, `domain`, `image`, and `geolocation`. `social` and `darkweb` stay registered and run only when named in `--modules` or the API `modules` list.

## Provenance contracts

Report provenance is built by `ReportGenerator._build_provenance`. The frozen key set is:

`generated_at`, `target`, `input_type`, `investigation_id`, `scope`, `authorized_use`, `modules_run`, `module_count`, `source_urls`, `source_url_count`, `module_errors`, `global_errors`.

`generated_at` is timezone-aware ISO 8601. `modules_run` is the sorted finding keys. `source_urls` are unique `http` or `https` values found under a `url` key in findings. `tests/test_provenance_contract.py` freezes this key set against `examples/sample-username-case.json`.

Ingest records carry a second provenance object with keys `tool`, `tool_version`, `ingested_at`, `source_sha256`, and `url`. The stored URL is the value from the file, unchanged. HTML and Markdown reports escape imported fields. Profile links render only for `http` and `https` URLs.

`ghost ingest` rejects a file larger than 50 MB and writes nothing when validation fails. A successful ingest is one SQLite transaction.
