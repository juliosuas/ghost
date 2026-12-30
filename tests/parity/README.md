# Ghost parity tests

Black-box tests for the public Ghost contract on this branch. They drive
`python -m ghost` and the Flask HTTP API. They do not import Ghost helpers to
inspect internals, and they do not copy collector implementations.

These tests are the parity bar for a rewrite: Ghost 1.0.0 must keep the same
CLI commands and flags, the same API routes, the same authorization and scope
behavior, the same provenance fields users can read, and the same fail-closed
security defaults.

## How to run

From the repository root, with the package installed (`python3 -m pip install -e ".[dev]"`):

```bash
python -m pytest tests/parity -q
```

The full suite, including the historical tests, is:

```bash
python -m ruff check ghost tests conftest.py
python -m ruff format --check ghost tests conftest.py
python -m pytest -q
```

Every CLI subprocess sets `GHOST_HOME` to a temporary directory. Flask tests
use either the Flask test client against a throwaway SQLite file or
`python -m ghost.backend.server` bound to `127.0.0.1`. They must not write the
platform default user data directory.

## Public contract these tests lock

### CLI

`python -m ghost --help` lists:

- `investigate`, `interactive`, `doctor`, `list`, `show`, `export`, `import`,
  `ingest`, `delete`

`investigate` flags:

- `--type` / `-T`, `--modules` / `-m`, `--output` / `-o`, `--format` / `-f`,
  `--no-ai`, `--scope`, `--authorized`

Case commands:

- `list --json` with `--limit` and `--offset`
- `show <id-or-prefix> --json`
- `export <id> [--output FILE]` (default name `ghost-case-<id>.json`)
- `import <case.json> [--replace]`
- `delete <id> --yes`
- `ingest FILE --tool sherlock|maigret|holehe [--case] [--scope] [--authorized]`
- `doctor` / `doctor --json`

`investigate --no-ai --format json --output …` writes a JSON report. The
current CLI does not insert that run into SQLite; `import` of the report does.
A JSON report includes a `provenance` object with:

`generated_at`, `target`, `input_type`, `investigation_id`, `scope`,
`authorized_use`, `modules_run`, `module_count`, `source_urls`,
`source_url_count`, `module_errors`, `global_errors`

CLI `investigate` records `--authorized` and `--scope` on the report. Omitting
`--authorized` stores `authorized_use: false`. That is current CLI behavior.

### Case files and storage

- `examples/sample-username-case.json` imports, shows, and exports.
- Export then import into a fresh `GHOST_HOME` round-trips the case.
- A copied `ghost.db` from one `GHOST_HOME` loads in another.
- Malformed JSON fails with a non-zero exit and imports nothing.
- Missing required case fields fail cleanly.
- Unsafe case ids (`..`, path separators) are rejected and nothing is imported.

### Ingest

Each file under `tests/fixtures/ingest/` imports with the matching `--tool`.
`show --json` then exposes `findings.ingest.records[].provenance` with
`tool`, `tool_version`, `ingested_at`, `source_sha256`, and `url`. Claimed
Sherlock CSV URLs are stored exactly as written. Sherlock `.txt` without a
subject fails unless `--case` is passed.

Ingest reads local files only.

### API

| Route | Auth | Notes |
|---|---|---|
| `GET /api/health` | none | `{"status": "ok"}` |
| `POST /api/investigate` | token | `authorized_use` must be JSON `true` |
| `GET /api/investigations` | token | list cases |
| `GET /api/investigation/<id>` | token | full case |
| `GET /api/investigation/<id>/graph` | token | `{nodes, links}` |

Send `X-Ghost-Token: <token>` or `Authorization: Bearer <token>`. Case routes
return 401 without a valid token. An empty configured token fails closed.
`POST /api/investigate` returns 202 `{id, status, target}` and the case later
reads as `completed`.

`python -m ghost.backend.server` refuses to start when `GHOST_SECRET_KEY` or
`GHOST_API_TOKEN` is missing.

### Security defaults (`ghost doctor`)

Doctor exits 1 and JSON `ok: false` when:

- `GHOST_SECRET_KEY` is missing or an insecure default such as `ghost-dev-key`
- `GHOST_API_TOKEN` is empty
- `GHOST_HOST` is set to a non-loopback address such as `0.0.0.0`

Unset `GHOST_HOST` is allowed for CLI-only use. Loopback plus a real secret
and token lets doctor exit 0.

## Network and fixtures

Synthetic data only: `demo_user`, `demo_user@example.com`, `example.com`.

Investigate tests pass `--no-ai` and do not require real sites. Username HTTP
is stubbed at the aiohttp session boundary (`tests/parity/offline/sitecustomize.py`
for subprocesses, an equivalent monkeypatch for the Flask test client). The
stub returns HTTP 404 so the run finishes offline.

## Gaps

- The interactive TTY menu is not driven here. `interactive --help` is covered;
  a non-TTY session aborts at the first prompt.
- Live collector hits against real platforms are not asserted. Offline
  investigate checks completion, report fields, and provenance keys, not
  found-profile counts from the public internet.
- Optional PDF (`weasyprint`) and experimental `--modules social|darkweb`
  collectors are outside this parity bar.
- Dashboard HTML is not shipped; `/` is not part of the locked API contract.
