# Ghost 1.0 rewrite plan

Stack of five PRs from `main`. Each PR is one change with its own verification. The current `ghost/` package stays the public implementation until PR 5. PRs 1–4 add a new `ghost1/` tree that is independently runnable. PR 5 switches the public entrypoints to the new implementation and deletes the old package.

Do not wrap, move, or rename old modules into the new tree. Reimplement from `docs/behavioral-spec.md`.

Public contract after PR 5:

- `python -m ghost`
- `ghost` console script
- `python -m ghost.backend.server`

During PRs 1–4 the new tree is invoked as `python -m ghost1` and `python -m ghost1.backend.server`. Existing tests keep importing `ghost` and stay green.

Python 3.10+. Same runtime dependencies. Tests use synthetic data and mocks only.

## PR 1 — `feat(ghost1): add typed runtime, paths, and SQLite case store`

**Against:** `main`

**Change:** Create `ghost1` with domain types, config/layout parsing, private path preparation, schema-v2 SQLite store, and a minimal `python -m ghost1` that can `list`, `show`, `export`, `import`, and `delete`. No collectors, no ingest, no Flask yet.

**Independently runnable:** `GHOST_HOME=... python -m ghost1 import examples/sample-username-case.json` then `list --json` / `show` / `export` / `delete --yes`.

**Old package:** unchanged. `python -m ghost` still serves users.

**Verification:**

- New tests: path precedence (`DATABASE_URL` > `GHOST_HOME` > platformdirs), modes `0700`/`0600`, v1 column migration, v2 round-trip, unsafe case-id rejection, sample import, missing `completed_at` fails cleanly, unsupported `DATABASE_URL` fails cleanly.
- `python -m pytest -q` (existing suite) stays green.
- `python -m ruff check ghost ghost1 tests conftest.py`

## PR 2 — `feat(ghost1): add local Sherlock, Maigret, and Holehe ingest`

**Against:** PR 1

**Change:** Add `ghost1.ingest` and `python -m ghost1 ingest`. Same formats, 50 MiB cap, provenance keys, transactional write, clean failures.

**Independently runnable:** ingest each file under `tests/fixtures/ingest/` with the matching `--tool`, then `show --json`.

**Old package:** unchanged.

**Verification:**

- Fixture ingest creates readable cases with exact claimed URLs and provenance keys `tool`, `tool_version`, `ingested_at`, `source_sha256`, `url`.
- Sherlock `.txt` without `--case` imports nothing.
- Malformed CSV/JSON/size/UTF-8 writes nothing.
- Existing tests stay green.

## PR 3 — `feat(ghost1): add collectors, investigate, reports, and doctor`

**Against:** PR 2

**Change:** Add the eight collectors behind the shared protocol, investigation pipeline, report writer, and `python -m ghost1 investigate|doctor|interactive`. Experimental `social`/`darkweb` stay off unless named. `--no-ai` is a request flag. CLI investigate writes a report and does not insert SQLite.

**Independently runnable:** offline `python -m ghost1 investigate demo_user --type username --modules username --no-ai --authorized --format json --output ...` with HTTP mocked; `python -m ghost1 doctor --json`.

**Old package:** unchanged.

**Verification:**

- JSON report contains the frozen provenance keys and does not create a SQLite row.
- Default username routing does not run social/darkweb; `--modules social` does.
- Doctor fails closed on missing secret/token and on `GHOST_HOST=0.0.0.0`; unset host is OK.
- HTML/Markdown escape ingest payloads; PDF stays inside the case directory.
- Collector tests mock HTTP/DNS/subprocess. No live network.
- Existing tests stay green.

## PR 4 — `feat(ghost1): add token-authenticated Flask API`

**Against:** PR 3

**Change:** Add `ghost1.api` app factory and `python -m ghost1.backend.server`. Same five routes, auth, CORS, rate limit, `authorized_use: true`, running-status overlay, and startup refusal without secret/token.

**Independently runnable:** start the ghost1 server on loopback with test secrets; `GET /api/health`; token-gated list/detail/graph; `POST /api/investigate` returns 202 and later `completed`.

**Old package:** unchanged. `python -m ghost.backend.server` still starts the old server.

**Verification:**

- Health public; case routes 401 without token; empty configured token fails closed.
- Investigate without `authorized_use: true` is 400.
- Non-list `modules` is 400.
- Imported sample is readable over the API, including a target graph node.
- Server refuses to start without `GHOST_SECRET_KEY` or `GHOST_API_TOKEN`.
- Existing tests stay green.

## PR 5 — `feat(ghost)!: cut over to ghost1 and delete the old package`

**Against:** PR 4

**Change:** Install the new implementation as package `ghost`, point `python -m ghost`, the `ghost` console script, and `python -m ghost.backend.server` at it, set version `1.0.0`, and delete the old `ghost/` implementation (`core/`, `modules/`, `ai/`, `ui/`, old `backend/db.py`, old server module). Keep `templates/report.html`. Update docs that name internal modules only where the public contract requires it.

**Old package:** deleted. No compatibility shim that imports old collectors or the old store.

**Verification:**

- `python -m ghost --help` lists the nine commands and investigate flags.
- Parity suite `python -m pytest tests/parity -q` if present on the branch, plus `python -m pytest -q`.
- Sample import/export, ingest fixtures, offline investigate provenance, API token gate, doctor fail-closed, copied `ghost.db`, home `0700`, database `0600`.
- `python -c "import ghost.core"` fails or no longer resolves to the old tree.
- Ruff on the new package and tests.

## Sequencing rules

- First PR targets `main`.
- Each later PR targets the previous rewrite branch.
- Intermediate PRs keep old tests green because they do not edit `ghost/`.
- No PR adds collectors, sources, or surveillance features.
- Existing SQLite v2 files and the sample JSON case must load after PR 1 and after PR 5.
- Malformed imports fail cleanly starting in the PR that introduces that command.

## Out of scope for the stack

- PostgreSQL
- Dashboard HTML
- Persisting correlations or report provenance into SQLite
- New CLI commands
- Publishing to PyPI
