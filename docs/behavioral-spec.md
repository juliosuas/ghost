# Ghost 1.0 behavioral specification

This document is the falsifiable public contract for Ghost 1.0.0. It records user-visible behavior of the current tool (CLI, API, storage, ingest, reports, doctor, paths, and security defaults). A rewrite is correct only when these statements remain true, except where a row is marked **1.0 tightening**. Those tightenings keep the same command or route and make a currently unclean failure fail closed.

Ghost is a local, single-user case-file tool for authorized investigations and self-audits. It does not add collectors, surveillance, doxxing, or covert tracking.

Synthetic fixtures used throughout: `demo_user`, `demo_user@example.com`, `*.example.com`.

## 1. Entrypoints and version surface

| Entrypoint | Behavior |
|---|---|
| `python -m ghost` | Same CLI as the `ghost` console script. |
| `ghost` | Console script defined as `ghost.cli:main`. 1.0 keeps the script name and help surface. |
| `python -m ghost.backend.server` | Starts the Flask API after runtime secret/token checks. |
| Package version | `1.0.0` in `pyproject.toml` and `ghost/__init__.py`. |
| Python | 3.10, 3.11, 3.12 (CI). `requires-python = ">=3.10"`. |
| Runtime deps | Keep the current `pyproject.toml` runtime set unless a later change justifies a drop: `requests`, `aiohttp`, `asyncio-throttle`, `python-dotenv`, `platformdirs`, `rich`, `click`, `flask`, `flask-cors`, `openai`, `phonenumbers`, `dnspython`, `beautifulsoup4`, `Pillow`, `exifread`, `jinja2`, `geopy`. Optional extra `full` stays optional (`weasyprint`, `sherlock-project`, and the unused extras already listed). |

`python -m ghost --help` lists commands: `investigate`, `interactive`, `doctor`, `list`, `show`, `export`, `import`, `ingest`, `delete`.

Unknown commands exit 2 with Click’s `No such command` message. `ghost diff` is not a command.

## 2. Configuration inputs

Process environment is the source of truth. A `.env` file is loaded when the runtime is built, via `python-dotenv`, walking upward from the installed config module’s directory. From a source checkout, a repo-root `.env` is found even when cwd differs. A cwd `.env` may also load for keys that are still unset. Already-set environment variables are not overridden. Importing config does not prepare storage.

Blank or whitespace-only `GHOST_HOME` and `DATABASE_URL` are treated as unset.

| Variable | Role | Default / unset behavior |
|---|---|---|
| `GHOST_HOME` | Writable home for `data/` and `investigations/` | Unset: `platformdirs.user_data_dir("ghost")` (Linux: `~/.local/share/ghost`). `~` is expanded. Relative values resolve against the process cwd. |
| `DATABASE_URL` | SQLite file only | Unset: `<home>/data/ghost.db`. Wins over `GHOST_HOME` for the database file. Investigations still live under the home. |
| `GHOST_SECRET_KEY` | Flask signing key | Unset/empty. No soft default of `ghost-dev-key`. |
| `GHOST_API_TOKEN` | API token | Unset/empty. |
| `GHOST_HOST` | Flask bind host | Code default `127.0.0.1` when unset. Doctor treats unset as CLI-only OK. |
| `GHOST_PORT` | Flask port | `5000` |
| `GHOST_DEBUG` | Flask debug | true only when the value lowercases to `true` |
| `OPENAI_API_KEY` | Optional LLM | Empty: heuristic analysis |
| `OPENAI_MODEL` | LLM model | `gpt-4o` |
| `HIBP_API_KEY`, `SHODAN_API_KEY`, `GOOGLE_API_KEY`, `GOOGLE_CX`, `TWITTER_BEARER_TOKEN`, `IPINFO_TOKEN`, `HUNTER_API_KEY`, `FULLCONTACT_API_KEY` | Optional collector keys | Empty: that optional source is skipped or reported unavailable |
| `RATE_LIMIT_REQUESTS` | API rate limit count | `60` |
| `RATE_LIMIT_PERIOD` | API rate limit window seconds | `60` |

Insecure `GHOST_SECRET_KEY` values (case-insensitive, stripped): empty, `ghost-dev-key`, `change-this-to-a-random-string`, `changeme`, `secret`, `secret-key`, `dev-key`, `development`.

### 2.1 Path precedence

Database location:

1. `DATABASE_URL` if set
2. else `$GHOST_HOME/data/ghost.db` if `GHOST_HOME` is set
3. else `platformdirs.user_data_dir("ghost")/data/ghost.db`

Home / investigations:

- `GHOST_HOME` if set, else platformdirs
- Investigations and default reports: `<home>/investigations/`
- `DATABASE_URL` does not move the investigations directory

`DATABASE_URL` forms that resolve:

- `sqlite:////absolute/path.db` → that absolute path
- `sqlite:///ghost.db` or `ghost.db` → `<home>/data/ghost.db`
- relative SQLite paths resolve under `<home>/data/`
- `:memory:` is accepted as an in-memory database
- any other scheme (for example `postgresql://...`) raises `Unsupported DATABASE_URL scheme '<scheme>'`

**1.0 tightening:** an unsupported `DATABASE_URL` must fail the process with a non-zero exit and that error text. It must not dump an uncaught traceback as the only user-facing result. Current `python -m ghost list` with `DATABASE_URL=postgresql://...` exits 1 after a traceback from import-time layout resolution.

### 2.2 Directory and file modes

When Ghost prepares storage:

- home, `data/`, and `investigations/` are created if needed and chmod `0700`
- an existing home directory looser than `0700` is tightened to `0700`
- the SQLite file is chmod `0600`
- WAL sidecars `ghost.db-wal` and `ghost.db-shm`, when present, are `0600` in observed runs
- chmod failures and a home owned by another uid are logged and do not abort startup
- default report files currently inherit the process umask (observed `0644` files under `0755` case directories). 1.0 keeps home/db modes; report-file mode is not a locked private-mode contract today

### 2.3 Legacy database copy

If the destination database does not exist and `DATABASE_URL` is unset, Ghost copies a legacy in-package `ghost/data/ghost.db` with the SQLite backup API (WAL included). The copy is never a move. The original stays in place and keeps its old mode. The destination is `0600`. An existing destination is never overwritten. If `DATABASE_URL` is set, no copy runs. Copy failure is logged and does not abort. Investigation reports left under the package `investigations/` directory are not migrated.

**1.0:** storage preparation happens when a command or the API needs paths, not as an import-time side effect of loading config. Observable result stays the same: first case command creates the home tree and database.

## 3. CLI group and root flags

`python -m ghost` with no command and no `--target` prints the banner, legal disclaimer, and interactive menu.

Root options (also used by `ghost --target ...`):

| Flag | Default | Meaning |
|---|---|---|
| `-t`, `--target` | none | If set and no subcommand, run an investigation |
| `-T`, `--type` | `auto` | `username` / `email` / `phone` / `domain` / `image` / `auto` |
| `-m`, `--modules` | none | Comma-separated collector names |
| `-o`, `--output` | none | Report path |
| `-f`, `--format` | `html` | `html` / `pdf` / `json` / `markdown` |
| `--no-ai` | off | Disable OpenAI; heuristic analysis |
| `--scope` | `authorized CLI investigation` | Recorded on the report |
| `--authorized` | off | Records `authorized_use: true` |

Every subcommand except `doctor` creates the SQLite schema on first use. `ghost list --json` on a fresh home prints `[]` and creates `<home>/data/ghost.db`.

A non-TTY `python -m ghost` with no args prints the menu and then aborts at the first prompt (exit 1). Interactive mode is part of the CLI; parity tests only lock `interactive --help`.

Interactive menu choices: username, email, phone, domain, image, full (`auto`), custom modules, exit. After the target (and optional custom modules), interactive mode asks for report format (`html` / `pdf` / `json` / `markdown`, default `html`) and confirms before starting. Interactive runs do not pass `--authorized` (so `authorized_use` is false) and do not ask for `--scope` (default CLI scope applies). Custom module selection lists `enabled_modules`, which excludes `social` and `darkweb`.

## 4. `investigate`

```
ghost investigate TARGET [--type/-T] [--modules/-m] [--output/-o] [--format/-f]
                  [--no-ai] [--scope] [--authorized]
```

Help lists `--type`, `--modules`, `--output`, `--format`, `--no-ai`, `--scope`, `--authorized`, and `TARGET`.

Observed behavior:

- Prints banner, disclaimer, and a start panel with target, type, modules, AI mode, scope, and authorized yes / not acknowledged.
- `--authorized` is optional. Omitting it still runs and records `authorized_use: false`.
- Default `--scope` is `authorized CLI investigation`.
- `--no-ai` forces heuristic analysis even if `OPENAI_API_KEY` is set.
- `--modules` is split on commas; each token is stripped. Unknown names are dropped. `--modules nosuch` completes with empty `findings` and exit 0.
- `--modules social` or `--modules darkweb` runs those collectors even though they are not in the default enabled list.
- If `--modules` is omitted, collectors come from input-type routing, filtered by `enabled_modules`.
- Writes a report. Does **not** insert a SQLite row. `ghost list --json` stays empty until `ghost import` of that report (or an API investigation).
- Default report path: `<home>/investigations/<id>/report.<ext>` where `<id>` is the new UUID. JSON uses `.json`, markdown/md uses `.md`, pdf uses `.pdf`, otherwise `.html`.
- `--output` writes that path and creates parent directories.
- JSON report keys: `id`, `target`, `input_type`, `scope`, `authorized_use`, `started_at`, `completed_at`, `status`, `findings`, `correlations`, `ai_analysis`, `summary`, `risk_score`, `errors`, `provenance`.
- Successful run ends with `status: completed`.
- CLI investigate does not require `GHOST_SECRET_KEY` or `GHOST_API_TOKEN`. `ghost investigate --help` succeeds when doctor would fail closed.

### 4.1 Input-type detection (`--type auto`)

| Target shape | Detected type |
|---|---|
| contains `@` and `.` | `email` |
| starts with `+`, or is digits after removing `-` and spaces | `phone` |
| contains `.`, no space, last label length ≤ 6 | `domain` |
| contains a space | `name` |
| otherwise | `username` |

A filesystem image path such as `photo.jpg` is detected as `domain` because of the dot rule. Image analysis runs when `--type image` is passed.

### 4.2 Default collectors by type

Experimental `social` and `darkweb` are never in these defaults.

| Type | Default modules |
|---|---|
| `username` | `username` |
| `email` | `email`, `username` |
| `phone` | `phone` |
| `domain` | `domain`, `geolocation` |
| `image` | `image` |
| `name` | `username` |
| `auto` after detection | routing of the detected type |

`enabled_modules` default: `username`, `email`, `phone`, `domain`, `image`, `geolocation`.

### 4.3 Collector data sources (same sources in 1.0)

No new sources. Tests use synthetic data and mocks only.

**username.** 70 built-in HTTP GET presence checks (status match, per-platform redirect flag). Username is stripped; original casing kept; if the target contains `@`, the substring after the last `@` is used. Optional Sherlock subprocess when `sherlock` is on `PATH` (`--print-found --timeout 15`, 120s cap). Result keys include `username`, `platforms_checked` (70), `profiles`, `found_count`, `not_found_count`, `errors`, `sherlock`. A found profile has `platform`, `url`, integer `status`.

The 70 platforms: GitHub, Twitter, Instagram, Reddit, TikTok, YouTube, LinkedIn, Pinterest, Tumblr, Medium, DeviantArt, Flickr, Vimeo, SoundCloud, Spotify, Steam, Twitch, Patreon, GitLab, Bitbucket, HackerNews, Keybase, About.me, Gravatar, Behance, Dribbble, 500px, Fiverr, ProductHunt, HackerRank, LeetCode, Codepen, Replit, NPM, PyPI, Docker Hub, Mastodon (social), Telegram, Cash App, Venmo, Snapchat, OnlyFans, Fansly, Linktree, Substack, Threads, Bluesky, Letterboxd, Goodreads, MyAnimeList, Chess.com, Lichess, Roblox (web), NameMC, Kaggle, Hugging Face, Hashnode, Dev.to, StackOverflow, BuyMeACoffee, Ko-fi, Gumroad, Notion, Trello, Clubhouse, Imgur, Giphy, Wattpad, AO3, Disqus.

**email.** Format/MX/provider/disposable check; HIBP breached-account when `HIBP_API_KEY` is set; Twitter/X and Spotify account probes; Hunter.io domain search when keyed; WHOIS of the mail domain when `whois` imports; Gravatar JSON/avatar. Result keys: `email`, `validation`, `breaches`, `accounts`, `domain`, `gravatar`.

**phone.** `phonenumbers` parse/validate/carrier/location/timezone/type. Numbers without `+` are prefixed `+1`. Public NumVerify-style validate URL and HEAD checks of `t.me` / `wa.me` links. Result includes formatted numbers, validity, carrier, location, timezone, type, `spam_check`, `social_media`.

**domain.** WHOIS (optional import), DNS A/AAAA/MX/NS/TXT/CNAME/SOA/SRV, crt.sh plus a fixed common-subdomain list, HTTPS homepage tech headers/CMS/CDN/analytics, TLS certificate on port 443, Wayback availability and first CDX timestamp.

**image.** Load local file or `http(s)` URL. EXIF via exifread or Pillow. MD5 and SHA-256 of bytes. Reverse-search URLs when the target is a URL; Google CSE when keys exist. Face detection only if `face_recognition` imports. GPS from EXIF; optional Nominatim reverse geocode.

**geolocation.** Resolve host to IPv4. ipinfo when `IPINFO_TOKEN` is set; otherwise/also `ip-api.com`. Shodan host lookup when `SHODAN_API_KEY` is set.

**social (experimental, opt-in).** HTTP/API probes: Instagram, X/Twitter (bearer token if set), Reddit about.json, TikTok, GitHub API, LinkedIn existence.

**darkweb (experimental, opt-in).** Ahmia clearnet search, HIBP breaches/pastes when keyed, Google CSE paste queries when keyed, DeHashed stub (`available: false`).

A collector exception becomes `findings[name] = {"error": "<message>"}` and an entry in `errors`. Other collectors still run. Correlation, analysis, and summary errors append to `errors` and do not abort the run.

Without an OpenAI key, or with `--no-ai`, analysis is heuristic. Empty findings yield `risk_score` `0.1`. Summary is a short heuristic paragraph that includes the target.

## 5. Case commands

IDs may be a full id or a unique prefix. Lookup: exact id, else prefix match among `list_investigations(limit=500)` newest-first. Zero matches: `No investigation found for '<id>'`. Multiple prefix matches: `Investigation prefix '<id>' is ambiguous`. Both exit non-zero.

### 5.1 `list`

`--limit` default 10, `--offset` default 0, `--json` optional.

JSON array of objects with keys: `id`, `target`, `input_type`, `scope`, `authorized_use` (boolean), `status`, `started_at`, `completed_at`, `risk_score`, `summary`. Newest `started_at` first.

Human table columns: ID (first 8 characters), Target, Type, Status, Risk as percent, Authorized yes/no, Scope. Empty store prints `No saved investigations yet.`

### 5.2 `show`

`--json` prints the stored case (see §8). Human output prints ID, target, type, status, risk percent, authorized yes/no, scope, optional summary, findings module names, and graph node/link counts.

Sample case `a1b2c3d4` shows target `demo_user`. After import of the sample, the graph is `1 nodes, 0 links` because sample profile `status` is `synthetic`, and only username profiles with `status == "found"` become graph nodes.

### 5.3 `export`

`--output` / `-o` optional. Default file: `ghost-case-<full-id>.json` in the cwd. Creates parent directories of `--output`. Writes the same JSON object `show --json` returns (`indent=2`).

If the stored id is not a safe file name and `--output` is omitted, export fails and tells the user to pass `--output`. Explicit `--output` still works for a stored unsafe id.

### 5.4 `import`

`ghost import CASE_FILE [--replace]`

- File must exist.
- Invalid JSON: exit non-zero, message contains `Invalid JSON case file`, nothing imported.
- JSON that is not an object: treated as missing required fields (`missing: id, input_type, started_at, status, target`).
- Required keys: `id`, `target`, `input_type`, `status`, `started_at`. Missing keys: `Invalid Ghost case file; missing: ...`, nothing imported.
- Unsafe id (`""`, `.`, `..`, `/`, `\`, absolute path, NUL): `Nothing was imported.`
- Existing id without `--replace`: `already exists`. `--replace` overwrites.
- Integer ids are accepted and stored as decimal text (`12345`).
- `completed_at: null` imports.
- Extra keys such as `provenance`, `correlations`, `ai_analysis`, or unknown fields are accepted on input and are **not** stored. After import, `show --json` / `export` omit them.
- Sample `examples/sample-username-case.json` imports; id `a1b2c3d4-e5f6-4789-8abc-def012345678`; target `demo_user`; `authorized_use` true; scope `authorized self-audit demo`; username `found_count` 3; `platforms_checked` 70.

**1.0 tightening:** a case object that has the five required keys but omits `completed_at` currently raises `KeyError: 'completed_at'` and a traceback. 1.0 must exit non-zero with a clean error and import nothing. Valid files that include `completed_at` (including null) keep working.

Import does not require `--authorized`. Authorization comes from the file (`authorized_use` missing/false stays false).

### 5.5 `delete`

`--yes` skips confirmation. Without `--yes`, a confirmation prompt defaults to no; non-TTY abort exits 1 and leaves the case. Successful delete removes the investigation and cascaded findings, entities, and relationships.

### 5.6 `ingest`

```
ghost ingest FILE --tool sherlock|maigret|holehe [--case ID_OR_NAME] [--scope] [--authorized]
```

`--tool` is required. Default `--scope` is `authorized tool ingest`. `--authorized` records authorization on create, or sets `authorized_use` true on an existing case when the flag is present.

Reads the local file only. Does not fetch URLs, spawn Sherlock/Maigret/Holehe, or run `investigate`.

Success prints `Created case` or `Updated case`, the case id, target, record count, and SHA-256 of the raw file bytes.

Failure raises a Click error whose text ends with `Nothing was imported.`

`--case` empty or surrounded by whitespace: `--case must be a non-empty id or name without surrounding whitespace`.

`--case` resolution order: exact id, unique id prefix, unique target name. No match: the value becomes a new case target. Ambiguous prefix or ambiguous target name fails and writes nothing.

If `--case` is omitted, the parser subject is the new target. Sherlock `.txt` has no subject and fails unless `--case` is passed. A renamed Holehe CSV with no official filename fails unless `--case` is passed.

A second ingest onto an existing case appends records, keeps other findings and the existing summary, replaces ingest-tagged graph entities, and updates `completed_at`.

## 6. Ingest formats and limits

Maximum file size: 50 MiB (`50 * 1024 * 1024`). `stat` rejects a larger file before open. The read itself stops after one byte past the cap and rejects growth. Empty files fail. Non-UTF-8 fails. Validation finishes before any database write. A failed write rolls back.

Each stored record includes `tool`, `source_name`, and `provenance` with keys exactly:

`tool`, `tool_version`, `ingested_at`, `source_sha256`, `url`

`tool_version` is always JSON `null` for the formats accepted today. `url` is the source URL unchanged, or `null` when the format has no URL. `ingested_at` is UTC ISO-8601.

### 6.1 Sherlock

Accepted:

- CSV header exactly `username,name,url_main,url_user,exists,http_status,response_time_s`. `exists` ∈ {Claimed, Available, Unknown, Illegal, WAF}. One username per file. Empty username or `url_user` fails. `http_status` integer or empty. `response_time_s` number or empty. Extra columns fail.
- TXT: one URL per non-empty line (`://`, no spaces), optional last line `Total Websites Username Detected On : N` whose N must equal the URL count. All records `Claimed`.
- Console transcript, including ANSI SGR: `[*] Checking username NAME on:`, `[+] Site: URL` (optional `[Nms]`), optional `[-] Site: reason`, `[*] Search completed with N results`. Footer count must match claimed lines. Lines after the footer ignored. Color codes must not alter username/site/URL text.
- JSON array of CSV-row objects, or object keyed by site with those fields. `url_user` and `exists` required. Extra keys rejected. Site-manifest JSON (`urlMain` or `errorType`) rejected: Sherlock `--json` loads site data and does not write results.

Fixture `sherlock-demo_user.csv` claimed URL is stored exactly as `https://example.com/demo_user/%2e%2e?x=1&y=2`.

### 6.2 Maigret

- `--json simple`: object keyed by site. Required `username`, `url_user`, `status.status == "Claimed"`. If `status.url` is present it must equal `url_user`. Extra Maigret keys are ignored, not rejected. Empty object is a valid no-hit report.
- `--json ndjson`: one claimed object per line, plus `sitename`. Blank lines fail.
- A JSON array fails.
- More than one username fails.
- Deeply nested JSON fails as an ingest error.

### 6.3 Holehe

CSV headers, in order:

- `name,domain,method,frequent_rate_limit,rateLimit,exists,emailrecovery,phoneNumber,others`
- or error-row `name,domain,rateLimit,error,exists,emailrecovery,phoneNumber,others`

Booleans are the strings `True` / `False`. `others` is stored as the raw cell and is not evaluated. `exists` true → status `Claimed`, false → `Available`. `url` is null. Email comes from `--case` or filename `holehe_<unix-timestamp>_<email>_results.csv`.

CSV field-size limit errors are ingest errors.

## 7. HTTP API

Start: `python -m ghost.backend.server`.

Startup refuses to bind when:

- `GHOST_DEBUG` is not true and `GHOST_SECRET_KEY` is missing or insecure (`Ghost API refused to start: GHOST_SECRET_KEY ...`)
- `GHOST_API_TOKEN` is empty (`GHOST_API_TOKEN is required to start the Flask API...`)

Debug mode allows a missing/insecure secret. The token is still required to start. Bind host defaults to `127.0.0.1`.

CORS allows only `http://127.0.0.1:<port>`, `http://localhost:<port>`, `http://127.0.0.1:5000`, `http://localhost:5000`. `Access-Control-Allow-Origin` is never `*` and never an arbitrary foreign origin. Credentials are not supported.

### 7.1 Auth

`GET /api/health` is public and returns `{"status": "ok"}`. It is not rate-limited.

Every other `/api/*` route:

- `OPTIONS` skips auth
- otherwise rate-limited per client IP, then token-checked
- token from `Authorization: Bearer <token>` or `X-Ghost-Token`
- comparison is constant-time
- missing/wrong/non-ASCII token → 401 `{"error": "unauthorized"}`
- empty configured token fails closed (401) even if the client sends a header
- rate limit exceeded → 429 `{"error": "rate limit exceeded"}`

Dashboard HTML is not shipped. `GET /` and `GET /ui/<file>` currently 404. They are not part of the locked API contract.

Unknown investigation id on GET detail or graph: Flask 404 (HTML error body today).

### 7.2 Routes

| Method | Path | Auth | Success |
|---|---|---|---|
| GET | `/api/health` | none | 200 `{"status":"ok"}` |
| POST | `/api/investigate` | token | 202 `{"id","status":"running","target"}` |
| GET | `/api/investigations` | token | 200 JSON array (same summary shape as CLI list). Default `limit=50`, `offset=0`. Non-integer `limit` falls back to the default and still 200. |
| GET | `/api/investigation/<id>` | token | 200 full stored case. If that id is still in the in-memory running map, `status` is forced to `running`. Exact id only; prefixes are not resolved. |
| GET | `/api/investigation/<id>/graph` | token | 200 `{"nodes":[...],"links":[...]}` |

`POST /api/investigate` JSON body:

- Target: `target`, else the first present of `email`, `username`, `name`, `phone`. If `input_type` is `auto` and a field name supplied the target, that field name becomes `input_type` (`name` stays `name`).
- No target: 400 `Provide at least one of: target, name, email, phone, username`
- `authorized_use` must be JSON boolean `true`. Missing, `false`, or string `"true"`: 400 `authorized_use must be true for API investigations` plus the detail sentence about authorized use.
- Optional `modules` (list of names), `scope` (default `authorized API investigation`), `input_type` (default `auto`).
- A case row is inserted immediately with `status: running`, then a background thread runs the investigation and saves the completed case under the same id.
- `authorized_use: true` is case metadata. It does not replace the API token.
- `"modules": []` is treated as omitted (default routing). A string `modules` value is accepted by the current server and results in no collectors running, because the investigator iterates the string as characters. 1.0 keeps list-of-names as the documented contract; a non-list `modules` value should fail 400 rather than silently run nothing (**1.0 tightening**).
- After completion, GET detail includes findings. `correlations` and `ai_analysis` are not present on the stored case (same persistence gap as CLI import).

Graph node: `id`, `label` (value truncated to 60 chars), `type`, `platform`, `confidence`. Link: `source`, `target`, `type`, `confidence`. Links whose endpoints are missing from the node set are omitted.

## 8. SQLite schema and stored case shape

File: resolved database path. `PRAGMA journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`. Schema version marker: `schema_migrations.version = 2`.

Tables:

**investigations:** `id` TEXT PK, `target` TEXT NOT NULL, `input_type` TEXT NOT NULL, `scope` TEXT DEFAULT `''`, `authorized_use` INTEGER NOT NULL DEFAULT 0, `status` TEXT NOT NULL DEFAULT `pending`, `started_at` TEXT NOT NULL, `completed_at` TEXT, `summary` TEXT DEFAULT `''`, `risk_score` REAL DEFAULT 0.0, `errors` TEXT DEFAULT `[]`, `created_at` TEXT NOT NULL DEFAULT `datetime('now')`.

**findings:** `id`, `investigation_id` FK cascade, `module_name`, `data` JSON text, `collected_at`.

**entities:** `id`, `investigation_id` FK cascade, `entity_type`, `value`, `platform`, `confidence`, `metadata` JSON text.

**relationships:** `id`, `investigation_id` FK cascade, `source_entity_id`, `target_entity_id`, `relationship_type`, `evidence`, `confidence`.

**schema_migrations:** `version` PK, `applied_at`.

Indexes exist on investigation target/status/created_at, entity investigation and type/value, findings investigation, relationships investigation.

A v1 database that lacks `scope` and `authorized_use` is opened by current `list`/`show`: columns are added, existing rows read with `scope ""` and `authorized_use false`, and schema version 2 is recorded. 1.0 must load that database and current v2 files, including a `ghost.db` copied with its WAL/SHM sidecars into another `GHOST_HOME`.

`show --json` / API detail / export keys today:

`id`, `target`, `input_type`, `scope`, `authorized_use`, `status`, `started_at`, `completed_at`, `summary`, `risk_score`, `errors`, `created_at`, `findings`, `entities`, `relationships`

Not stored: `correlations`, `ai_analysis`, report `provenance`.

Entity extraction on save:

- always a `target` entity
- username profiles with `status == "found"` → `profile` + `has_profile` (confidence 0.8)
- social profiles → `profile` + `has_profile` (0.9)
- ingest claimed records with URL → `profile` + `has_profile` (0.6), metadata `{ingest_tool, provenance}`
- ingest claimed records without URL but with `fields.domain` → `account` + `has_account` (0.6)
- email findings with `email` → `email` + `has_email`
- email breaches → `breach` + `breached_in`
- correlation identities/locations, when present on the save payload, become entities (identities usually absent after reload)

`INSERT OR REPLACE` on the investigation row rewrites stored columns from the payload. `created_at` is the SQLite insert time, not the original investigation start.

## 9. JSON case file (portable)

Minimum accepted object: `id`, `target`, `input_type`, `status`, `started_at`. Practical files also carry `completed_at`, `scope`, `authorized_use`, `summary`, `risk_score`, `errors`, `findings`.

`examples/sample-username-case.json` is the shipped portable case. Investigate JSON reports are importable; after import they lose `provenance`, `correlations`, and `ai_analysis`.

Export/import round-trip of a stored case into a fresh `GHOST_HOME` restores id, target, findings, scope, and authorization.

## 10. Reports

Formats: `html` (CLI default), `json`, `markdown` or `md`, `pdf`.

JSON: investigation dict plus `provenance`. Written UTF-8, `indent=2`.

Report provenance keys, frozen:

`generated_at`, `target`, `input_type`, `investigation_id`, `scope`, `authorized_use`, `modules_run`, `module_count`, `source_urls`, `source_url_count`, `module_errors`, `global_errors`

- `generated_at`: timezone-aware ISO-8601
- `modules_run`: sorted finding keys
- `source_urls`: unique `http://` or `https://` values found under key `url` anywhere in findings, sorted
- `module_errors`: finding objects that contain `error`
- sample case provenance: `modules_run ["username"]`, three `*.example.com` URLs, `authorized_use true`, scope `authorized self-audit demo`

Markdown: heading `# Ghost investigation report`, escaped fields, ingested records section, other findings JSON, errors, provenance. HTML in values is escaped; Markdown metacharacters are backslash-escaped. `javascript:` URLs are not turned into links.

HTML: Jinja autoescape on. Profile and ingest links are emitted only for `http`/`https` URLs with a host and no spaces/controls. Stored URLs are not rewritten. From a source checkout, `templates/report.html` is used. That template currently has no Provenance heading. If the template file is missing, a built-in fallback template is used and that fallback does include a Provenance section. Username profile cards in the shipped template include only profiles whose `status` is `found`.

PDF: write sibling HTML (`report.pdf` → `report.html` in the same directory; `case.pdf` → `case.html`), then WeasyPrint if installed. If WeasyPrint is missing, the returned path is the HTML file. Default PDF output stays inside `<home>/investigations/<id>/`. A case id containing `.pdf` must not rewrite another case directory.

Unsafe stored ids refuse the default report directory and require an explicit output path.

Imported ingest payloads with `<script>`, `onerror`, or Markdown injection are stored unchanged and neutralized in HTML/Markdown output.

## 11. Doctor

`ghost doctor` prints a table (Check, Status, Detail). Failures with severity `error` print `FAIL` and exit 1. Warnings print `WARN` and do not by themselves fail the process.

`ghost doctor --json` prints:

```json
{"ok": false, "error_count": 2, "warning_count": 0, "checks": [{"name": "...", "ok": false, "detail": "...", "severity": "error"}]}
```

`ok` is true only when no error-severity check failed. Help text names `GHOST_SECRET_KEY`, `GHOST_HOST`, `GHOST_API_TOKEN`, and states that CLI `investigate` is not blocked.

Checks, in current order:

| Name | Severity | Pass condition |
|---|---|---|
| `database` | error | SQLite opens and `SELECT 1` works. Unsupported `DATABASE_URL` fails with the scheme error. |
| `GHOST_SECRET_KEY` | error if missing/insecure; warn if set but shorter than 16 | Live env, not Config defaults. Missing detail contains `missing`. Insecure detail contains `insecure`. |
| `GHOST_HOST` | error | Unset/blank: OK, detail contains `unset`. Set: loopback only (`127.0.0.1`, `localhost`, `::1`, case-insensitive; brackets stripped). `0.0.0.0` fails and the detail contains `0.0.0.0`. |
| `GHOST_API_TOKEN` | error | Non-empty. Empty detail contains `empty`. |
| `OpenAI key` | warn | Optional |
| `HTTP collection` | error | `aiohttp` importable |
| `CLI UI` | error | `rich` importable |
| `REST API` | error | `flask` importable |
| `Phone module` | error | `phonenumbers` importable |
| `Domain DNS module` | error | `dns` importable |
| `Sherlock optional username coverage` | warn | `sherlock` on PATH or not |
| `enabled modules` | error | non-empty enabled list |
| `data path` | warn (always ok today) | When `DATABASE_URL` wins: `<db path> (DATABASE_URL)`. Else `<data dir> (GHOST_HOME)` or `<data dir> (platformdirs)`. |
| `legacy reports` | warn | Present only when package `investigations/` contains files. Detail says they were not migrated. |
| `GHOST_HOME` | warn | Present only when `GHOST_HOME` is relative. Detail mentions relative and the cwd. |

Fresh clone with secret and token unset: exit 1, JSON `ok: false`, `error_count >= 2`, host check OK.

Secure env (secret ≥ 16, token set, host `127.0.0.1`): exit 0, `ok: true`.

A short non-placeholder secret warns in doctor and still allows API startup.

Doctor does not start Flask. CLI-only investigate remains usable when doctor fails.

Doctor itself creates/opens the database as part of the database check.

## 12. Path safety

A case id is safe as one path component when it is a non-empty string or int (not bool), not `.` or `..`, contains no `/`, `\`, or NUL, and `Path(id).name == id`.

Unsafe ids are rejected on import. Default export and default report paths refuse stored unsafe ids. Integer ids are safe.

## 13. Authorization and scope

- CLI investigate and ingest record `--authorized` and `--scope`. They do not refuse to run when `--authorized` is omitted.
- API investigate requires token **and** JSON `authorized_use: true`.
- Scope is stored on the case and copied into report provenance.
- `--authorized` is an acknowledgement recorded on the case. It is not authentication.
- Acceptable use remains: authorized investigations and self-audits only.

## 14. Experimental modules

`social` and `darkweb` are experimental and off by default. They are absent from default input-type routing and from `enabled_modules`. They run only when named in `--modules` (CLI) or `modules` (API).

## 15. Malformed input (clean-failure bar)

These already fail cleanly (non-zero, no partial import):

- invalid JSON case file
- missing required case fields
- unsafe case id
- duplicate case without `--replace`
- ingest parse/size/UTF-8/subject errors (`Nothing was imported.`)
- unknown CLI command
- missing case on show/export/delete
- ambiguous prefix

**1.0 tightenings** (same commands, clean failure):

- case import missing `completed_at` key
- unsupported `DATABASE_URL` on CLI startup
- API `modules` that is not a list of strings

## 16. Out of contract / not shipped

- Dashboard HTML UI
- PostgreSQL
- `ghost diff`
- PyPI package publication
- New collectors or new remote sources
- Live public-site hit counts (offline tests stub HTTP)

## 17. Compatibility checklist

A 1.0 build satisfies this spec when all of the following hold on a fresh `GHOST_HOME`:

1. `python -m ghost --help` lists the nine commands and investigate flags.
2. Import sample → list/show/export round-trip.
3. Malformed JSON and unsafe ids import nothing.
4. Each ingest fixture imports with the matching `--tool` and exposes ingest provenance keys.
5. `investigate --no-ai --format json` writes provenance keys and does not create a SQLite row.
6. API health is public; case routes need the token; investigate needs `authorized_use: true`.
7. Doctor fails closed on missing secret/token and on `GHOST_HOST=0.0.0.0`.
8. Copied v2 `ghost.db` loads in another home. A v1 DB without scope columns still lists.
9. Home is `0700` and the database is `0600`.
10. `social` / `darkweb` stay off unless named.
