# Migrating to Ghost 1.0.0

Ghost 1.0.0 is a rewrite of the public CLI, API, store, ingest, collectors, reports, and doctor. Commands, flags, SQLite schema version 2, and JSON case files stay the same. Existing v2 databases need no conversion.

The old implementation packages `ghost.core`, `ghost.ui`, `ghost.modules`, `ghost.ai`, and `ghost.backend.db` are gone. `import ghost.core` and `import ghost.ui` raise `ModuleNotFoundError`. Use `python -m ghost`, the `ghost` console script (`ghost.cli:main`), and `python -m ghost.backend.server`.

See also [architecture](architecture.md), [module docs](modules.md), and the [behavioral spec](behavioral-spec.md).

## SQLite databases

Ghost still stores cases in one SQLite file. Default path: `<home>/data/ghost.db`, where home is `GHOST_HOME` or the platformdirs user data directory (`~/.local/share/ghost` on Linux). `DATABASE_URL` still overrides only the database file.

### Schema version 2

A v2 database (`schema_migrations.version = 2`, with `scope` and `authorized_use` on `investigations`) loads as-is. Copy `ghost.db` together with any `ghost.db-wal` and `ghost.db-shm` sidecars into the new home if you move the file. Then run:

```bash
python3 -m ghost list --json
python3 -m ghost show <id-or-prefix>
```

No dump, re-import, or schema rewrite is required.

### Schema version 1

A v1 database that lacks `scope` and `authorized_use` is opened by `list`, `show`, `import`, and the other case commands. Ghost adds those columns, reads existing rows with empty `scope` and `authorized_use` false, and records schema version 2. Existing findings, entities, and relationships stay in place.

### Copied files and homes

Point `GHOST_HOME` at the directory that already holds `data/ghost.db`, or copy the database (and WAL sidecars) into that layout. If a leftover in-package `ghost/data/ghost.db` exists, the destination database is missing, and `DATABASE_URL` is unset, Ghost copies it with the SQLite backup API. The original file stays in place. Investigation reports left under a package `investigations/` directory are not migrated; `ghost doctor` warns when those files are present.

Home directory mode stays `0700`. Database file mode stays `0600`.

## JSON case files

`ghost import` still accepts portable case objects. Required keys: `id`, `target`, `input_type`, `status`, `started_at`. Practical files also carry `completed_at`, `scope`, `authorized_use`, `summary`, `risk_score`, `errors`, and `findings`.

`examples/sample-username-case.json` imports unchanged. Investigate JSON reports remain importable. After import, `show --json` and `export` omit `provenance`, `correlations`, and `ai_analysis`, matching earlier stored-case shape.

Integer ids still import and are stored as decimal text. `completed_at: null` still imports.

Re-importing the same id needs `--replace`.

## Import errors

Failed imports write nothing. The process exits non-zero. Typical messages:

| Input | Message contains |
|---|---|
| File is not JSON | `Invalid JSON case file` |
| JSON is not an object | `Invalid Ghost case file; missing: id, input_type, started_at, status, target` |
| Required key missing | `Invalid Ghost case file; missing: ...` |
| `completed_at` key omitted | `Invalid Ghost case file; missing: completed_at` |
| Unsafe id (`""`, `.`, `..`, `/`, `\`, NUL, absolute path) | `Nothing was imported.` |
| Same id already stored, no `--replace` | `already exists` |

The missing-`completed_at` case is a 1.0 tightening. Earlier builds raised `KeyError: 'completed_at'` and a traceback. Valid files that include `completed_at` (including null) keep working.

## Other 1.0 tightenings

These keep the same command or route and fail closed:

- Unsupported `DATABASE_URL` (for example `postgresql://...`) prints `Unsupported DATABASE_URL scheme '<scheme>'` and exits non-zero, without a traceback as the only user-facing result.
- `POST /api/investigate` with `modules` that is not a list of strings returns HTTP 400 and `{"error": "modules must be a list of collector names"}`. A list of names, an empty list, or an omitted `modules` field keeps the previous routing.

## What you do not need to do

- No action for an existing v2 `ghost.db`.
- No change to Quick Start: `python3 -m ghost import examples/sample-username-case.json` then `python3 -m ghost export a1b2c3d4 --output exported-case.json`.
- No new collectors, sources, or CLI commands.
- No PostgreSQL setup. Non-SQLite `DATABASE_URL` values still fail.

Python callers that imported `ghost.core.investigator`, `ghost.core.config`, or `ghost.ui.cli` must switch to the CLI, the HTTP API, or the 1.0 modules under `ghost` (`ghost.runtime`, `ghost.investigate`, `ghost.store`, `ghost.cli`).
