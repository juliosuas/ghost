# Architecture

Ghost 1.0.0 is a local case-file tool. One investigation is one `Case`. Collectors write findings onto that case. `SqliteStore` persists the case. Reports add a frozen provenance block. The CLI and the Flask API open the same store. They do not share a process-wide database path.

## Package layout

```
ghost/
  __init__.py          package metadata
  __main__.py          python -m ghost
  core/
    models.py          Case, CaseFileError, import validation
    investigator.py    GhostInvestigator, Investigation, collector routing
    config.py          Config, load_config, ensure_storage on first use
    paths.py           GHOST_HOME, DATABASE_URL, legacy database copy
    ingest.py          local Sherlock, Maigret, and Holehe parsers
    correlator.py      identities, connections, timeline, locations
    report_generator.py HTML, JSON, Markdown, PDF reports and provenance
    doctor.py          local readiness checks
  modules/
    base.py            Collector protocol, CollectorResult, BaseCollector
    registry.py        build_collectors(config)
    *.py               one collector per source family
  ai/                  optional OpenAI analysis; heuristic fallback
  ui/cli.py            Rich CLI
  backend/
    store.py           SqliteStore, schema version 2
    server.py          Flask REST API
templates/             HTML report template
examples/              synthetic sample case and report snippet
tests/                 pytest suite; synthetic fixtures only
```

Writable data lives outside the installed package. The default home is `platformdirs.user_data_dir("ghost")`. `GHOST_HOME` overrides that home. The default database file is `<home>/data/ghost.db`. Reports default to `<home>/investigations/<case-id>/`. `DATABASE_URL` overrides only the database file. Relative SQLite paths resolve under `<home>/data/`.

## Runtime objects

Callers construct the objects they need:

- `load_config()` builds a `Config` from the environment.
- `open_store()` builds a `SqliteStore` for the resolved database path and creates schema version 2 if needed.
- `build_collectors(config)` returns the typed collector map.
- `GhostInvestigator` receives config, collectors, an optional store, and an optional `ReportGenerator`.
- `ReportGenerator` receives an optional investigations directory. Tests pass a temporary directory instead of patching a module global.

There is no `DB_PATH` and no `ghost.backend.db` module.

## Case model

`ghost.core.models.Case` is the typed case file. Required import keys are `id`, `target`, `input_type`, `status`, `started_at`, and `completed_at`. Optional fields are `scope`, `authorized_use`, `summary`, `risk_score`, `errors`, `findings`, `correlations`, and `ai_analysis`.

`Case.from_mapping` is the only parser for a portable Ghost case file. Extra keys are allowed. Integer ids are allowed. `completed_at` may be null. Nested collections that storage walks must have the types storage already assumes: `findings` is an object of objects, each `profiles` list is a list of objects, `findings.email.breaches.breaches` is a list of objects, and `correlations.identities` and `correlations.locations` are lists of objects.

A case id must be a single file name. Path separators, `.`, and `..` are rejected because the id becomes a report directory name and the default export file name `ghost-case-<id>.json`.

`Case.to_dict` is the portable mapping. `Investigation.to_dict` serializes through `Case`. JSON files and SQLite rows stay dicts at the edges.

## Storage

Importing `ghost.core.config` does not create directories, open SQLite, or copy a legacy database. `ensure_storage()` prepares the layout on first use.

`SqliteStore.init()` creates tables if they are missing, adds `scope` and `authorized_use` on `investigations` when those columns are absent, and records version `2` in `schema_migrations`.

| Table | Role |
|---|---|
| `investigations` | One row per case |
| `findings` | One JSON payload per module name, including `ingest` |
| `entities` | Graph nodes extracted from the case |
| `relationships` | Graph edges such as `has_profile` and `has_email` |
| `schema_migrations` | Applied schema versions |

`SqliteStore.save` replaces the case row, rewrites findings, and rebuilds the graph. `save_ingest` replaces only the ingest finding and ingest-tagged entities. Existing 0.1.0 SQLite files open in place.

## Collectors

Every collector implements `collect(target, input_type)` and returns `CollectorResult`. The investigator stores `CollectorResult.as_finding()` under the collector name. Default routing uses `Config.enabled_modules`. `social` and `darkweb` stay registered and run only when named explicitly.

See [modules/README.md](modules/README.md).

## CLI and API boundaries

| Command | What it does |
|---|---|
| `investigate` | Runs collectors and writes a report file. It does not insert the SQLite case. |
| `import` | Parses a JSON case through `Case.from_mapping` and saves it. |
| `export` / `list` / `show` / `delete` | Read or remove stored cases. |
| `ingest` | Parses a local Sherlock, Maigret, or Holehe file. No network. |
| `doctor` | Readiness checks. Fails closed on insecure API defaults. |

The Flask API binds `127.0.0.1` by default. Case routes need `GHOST_API_TOKEN`. `POST /api/investigate` also requires `authorized_use: true`. The API writes cases to SQLite as investigations run.

## Provenance contracts

Report provenance keys:

`generated_at`, `target`, `input_type`, `investigation_id`, `scope`, `authorized_use`, `modules_run`, `module_count`, `source_urls`, `source_url_count`, `module_errors`, `global_errors`.

Ingest record provenance keys: `tool`, `tool_version`, `ingested_at`, `source_sha256`, and `url`.
