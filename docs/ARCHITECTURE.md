# Architecture

Ghost 1.0.0 is a local case-file workspace. One process owns one SQLite file.

## Packages

| Path | Owns |
|---|---|
| `ghost/core/models.py` | `Case` and import validation |
| `ghost/core/config.py` | Environment settings. Import does not create files. |
| `ghost/core/paths.py` | Home layout, file modes, legacy database copy, safe case ids |
| `ghost/backend/db.py` | SQLite schema version 2, case CRUD, graph rebuild |
| `ghost/core/investigator.py` | Collector routing, correlation, optional AI, summary |
| `ghost/core/ingest.py` | Offline Sherlock, Maigret, and Holehe parsers |
| `ghost/core/report_generator.py` | HTML, JSON, Markdown, and optional PDF reports |
| `ghost/core/doctor.py` | Local readiness checks |
| `ghost/ui/cli.py` | Click commands and Rich output |
| `ghost/backend/server.py` | Flask API, token gate, rate limit |
| `ghost/modules/` | Collectors |
| `ghost/ai/` | Optional OpenAI analysis and heuristic fallback |

## Case file

`Case` is the typed import shape. Required import keys are `id`, `target`, `input_type`, `status`, `started_at`, and `completed_at`. Extra keys are allowed. `authorized_use` and `scope` stay on the case.

SQLite stores the investigation row, per-module finding JSON, and a derived entity graph. Correlations and AI analysis are used to build the graph, then dropped on load. JSON reports still carry them.

## Storage

Path precedence is `DATABASE_URL`, then `GHOST_HOME`, then the platformdirs user data directory. Schema version stays 2. Opening a file adds `scope` and `authorized_use` when those columns are missing.

## Provenance

Report provenance keys are frozen in `tests/test_provenance_contract.py`. Ingest record provenance keys are `tool`, `tool_version`, `ingested_at`, `source_sha256`, and `url`.

## Authorization

CLI investigations record `--authorized` and `--scope`. The API requires `authorized_use: true` and `GHOST_API_TOKEN`. Token auth is not a substitute for authorization.
