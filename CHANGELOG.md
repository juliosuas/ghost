# Changelog

Ghost follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

The package version in `pyproject.toml` is **0.1.0**. There is no GitHub release tag yet. **The next tag should be `v0.1.0`.** When that release is cut, move the items below under `## [0.1.0] - YYYY-MM-DD` and leave `## [Unreleased]` empty (or with post-tag work only).

## [Unreleased]

### Security

- The SQLite database and investigation reports are stored outside the installed package (`GHOST_HOME`, or the platformdirs user data directory). The home directory is mode `0700` and the database file is mode `0600`. `DATABASE_URL` still overrides the database file.
- Flask API now requires `GHOST_API_TOKEN` on case-data routes (`Authorization: Bearer` or `X-Ghost-Token`). `/api/health` stays unauthenticated.
- `GHOST_HOST` defaults to `127.0.0.1` instead of `0.0.0.0`.
- `GHOST_SECRET_KEY` no longer soft-defaults to `ghost-dev-key`; missing or placeholder values fail outside debug when starting the API.
- In-memory rate limiting uses `RATE_LIMIT_REQUESTS` / `RATE_LIMIT_PERIOD` on `/api/*`.
- CORS is restricted to localhost origins (not `*`).
- Docker image runs as uid 1000, healthchecks use Python `urllib` (no curl on slim), and compose publishes `127.0.0.1` on the host.
- Docker Compose stores investigations on the named volume `ghost_investigations`. A missing `./data` or `./investigations` host directory is not created as root, so uid 1000 can write.
- The image build ignores `.env`, database files, and local `investigations/` so `COPY . .` cannot bake secrets or case data into the image.
- Compose publishes `127.0.0.1:${GHOST_PORT:-5000}` to that same container port and sets `GHOST_PORT` in the container, so a `.env` port no longer leaves the app listening on a different port than the mapping. The obsolete Compose `version` key is removed.

### Added

- `ghost ingest` imports a local Sherlock, Maigret, or Holehe report into a case file with per-record provenance. It does not contact the network or run `investigate`. HTML and Markdown reports escape imported fields.
- Provenance contract test freezes `_build_provenance` keys (`generated_at`, `target`, `input_type`, `investigation_id`, `scope`, `authorized_use`, `modules_run`, `module_count`, `source_urls`, `source_url_count`, `module_errors`, `global_errors`) against `examples/sample-username-case.json`.
- `ghost doctor` / `ghost doctor --json` fail closed on insecure server defaults: missing or placeholder `GHOST_SECRET_KEY`, non-loopback `GHOST_HOST`, empty `GHOST_API_TOKEN`. CLI-only `investigate --authorized --no-ai` is unchanged and does not start Flask.
- `.env.example` documents the locked names `GHOST_SECRET_KEY`, `GHOST_HOST`, and `GHOST_API_TOKEN`.
- 60-second Quick Start in the README using copy-paste commands that match the real CLI (`python3 -m pip install -e .`, `python3 -m ghost doctor`, `python3 -m ghost investigate … --no-ai --authorized`).
- Honest Ghost vs maigret comparison in Why Ghost (case files, provenance, multi-vector vs username-hunter coverage).
- Synthetic sample case and report snippet under `examples/` (fake usernames/emails only).
- Issue templates for good first issues and docs/questions.
- Screenshot placeholder path `docs/screenshots/demo.gif` documented in `docs/screenshots/README.md` (GIF not committed).

### Changed

- `ghost doctor` reports the resolved data path and its source (`DATABASE_URL`, `GHOST_HOME`, or `platformdirs`).
- A legacy in-package `ghost.db` is copied with the SQLite backup API (never moved, WAL included) into the new home once, only when the destination is missing and `DATABASE_URL` is unset. The original file is left in place. If the filesystem cannot hardlink the copy, Ghost falls back to an exclusive create; a failed migration is logged and does not abort startup.
- `ghost doctor` warns when `GHOST_HOME` is relative, or when legacy report files remain in the package `investigations/` directory. A `GHOST_HOME` that cannot be mode `0700`, or that is not owned by the current user, is logged and does not abort import.
- Docker sets `GHOST_HOME=/app/ghost` so data and investigations match the mounts at `/app/ghost/data` and `/app/ghost/investigations`.
- README positioning: local authorized case files + provenance, not "AI-Powered Platform." Social and darkweb modules marked experimental / not Quick Start defaults.
- Default investigations no longer auto-run experimental `social` or `darkweb` collectors. Opt in with `--modules social` / `--modules darkweb`.
- Ruff lint `select` pinned to the historical default (`E4`, `E7`, `E9`, `F`) so CI is not blocked by Ruff 0.12+ expanding rules on an unchanged codebase (this was the #12 main failure; kept from #13).

- README install path: editable source install is supported; `pip install ghost-osint` is marked unpublished (PyPI 404).
- README claims calibrated to the current CLI: OpenAI is optional, dashboard HTML is not shipped, PDF needs `weasyprint`, username coverage is 70 built-in HTTP checks plus optional Sherlock.
- README roadmap replaced with an explicit out-of-scope note; "Areas We Need Help" narrowed to testing and self-audit docs (no new modules, dashboard, or translations).
- README 60-second Quick Start uses the synthetic sample (`ghost import` / `ghost export`) so the first commands do not contact any site; `ghost doctor` is documented as an API readiness check that exits 1 on a fresh install, not as a step in the copy-paste. Coming next lists only open PR #24 (demo GIF).
- README and the self-audit demo now match the CLI: `ghost investigate` writes the report file; `ghost import` (or the API) inserts the SQLite case.

### Fixed

- The CLI prints case text (targets, scopes, summaries, findings, errors) as plain text. Rich used to read `[...]` in it as markup: bracketed text disappeared, and an unmatched closing tag such as `[/internal]` in a scope made `ghost list` and `ghost show` exit with a `MarkupError` traceback.
- README SQLite example `sqlite:///./ghost/data/ghost.db` resolved to `/ghost/data/ghost.db` at the filesystem root. It now uses `sqlite:///ghost.db` (stored at `ghost/data/ghost.db`), matching `.env.example`.

### Notes for the next tag

- Tag **`v0.1.0`** from `main` after this docs work lands, matching `ghost/__init__.py` and `pyproject.toml`.
- Do not treat this changelog entry as a behavior-breaking CLI release; it is discoverability and contributor onboarding.
