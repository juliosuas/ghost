# Ghost 1.0 modules

Each module lists inputs, outputs, sources, limits, and failures. Public CLI and API behavior is defined in [behavioral-spec.md](behavioral-spec.md). Package layout is in [architecture.md](architecture.md).

Shared rules:

- No module reads process-global config or a module-level database path.
- Parse raw input at CLI, API, file, and environ boundaries.
- Collectors keep the current data sources only. Ghost 1.0 adds no collectors.
- Tests use synthetic data and mocks.

## `ghost.runtime`

**Inputs:** environ mapping, optional cwd.

**Outputs:** `Runtime` with `config`, `layout`, `store`, collector registry, reporter, and merged environ.

**Sources:** `ghost.config`, `ghost.paths`, `ghost.store`, collectors, reporter. Loads cwd `.env` without overriding keys already in the environ mapping.

**Limits:** one runtime per process entry. Importing the module does not prepare storage. `build_runtime` prepares private paths and opens the store.

**Failures:** `ConfigError` for unsupported `DATABASE_URL` or invalid port/rate-limit integers. CLI prints the message and exits non-zero. API server prints `Ghost API refused to start: ...` and exits non-zero.

## `ghost.domain`

**Inputs:** already-parsed field values.

**Outputs:** dataclasses and typed records listed in [architecture.md](architecture.md). Pure helpers: input-type detection, case-id safety, default module routing, experimental module set.

**Sources:** none (no I/O).

**Limits:** detection rules are ordered: `@` and `.` → email; `+` or digits after removing `-` and spaces → phone; `.` with no space and last label length ≤ 6 → domain; space → name; else username.

**Failures:** constructors reject an empty target where a request requires one. The case-id helper returns false rather than raising.

## `ghost.config`

**Inputs:** environ mapping.

**Outputs:** `Config`. Helpers: `is_insecure_secret_key`, `validate_flask_runtime`.

**Sources:** the mapping passed by the composition root.

**Limits:** host default `127.0.0.1`; port default `5000`; rate limit default 60 requests / 60 seconds; enabled modules exclude `social` and `darkweb`; request timeout 30s; max concurrent requests 20.

**Failures:** non-integer `GHOST_PORT` or rate-limit values raise `ConfigError`. Missing secrets stay empty in `Config` and are rejected later by Flask validation or doctor.

## `ghost.paths`

**Inputs:** environ mapping, optional legacy database path, optional package investigations dir.

**Outputs:** `Layout`; doctor detail strings; warnings for relative `GHOST_HOME` and leftover package reports; `prepare_storage` side effects on disk.

**Sources:** `GHOST_HOME`, `DATABASE_URL`, `platformdirs.user_data_dir("ghost")`, optional legacy `ghost/data/ghost.db`.

**Limits:** home/data/investigations mode `0700`; database mode `0600`; relative DB paths resolve under `<home>/data/`; legacy copy only when the destination is absent and `DATABASE_URL` is unset; copy uses SQLite backup; never overwrite; never move.

**Failures:** unsupported URL scheme → `ConfigError` (`Unsupported DATABASE_URL scheme '<scheme>'`). chmod, ownership, and copy failures are logged and do not raise. Relative `GHOST_HOME` is resolved against cwd and later warned by doctor.

## `ghost.store`

**Inputs:** database path; case payloads; ingest attach requests; list limit/offset; case ids.

**Outputs:** stored case, list of case summaries, graph JSON, booleans for delete.

**Sources:** SQLite file only.

**Limits:** schema version 2; WAL; foreign keys; busy timeout 5s; list default depends on caller (CLI 10, API 50); prefix search is not done here (CLI resolves prefixes via list). Entity extraction matches the behavioral spec, including username `status == "found"` and ingest claimed records.

**Failures:** missing case → `None` / false. Transaction error → rollback and raise. Opening a v1 DB migrates `scope` and `authorized_use`. Corrupt SQLite surfaces as a doctor database error.

Does not persist `correlations`, `ai_analysis`, or report `provenance`.

## `ghost.ingest`

**Inputs:** filesystem path, tool name `sherlock|maigret|holehe`, optional case selector, scope, authorized flag, optional ingest timestamp, store.

**Outputs:** investigation dict, imported record count, source SHA-256, created flag.

**Sources:** local file bytes only. No network, no subprocess, no `investigate`.

**Limits:** 50 MiB cap with stat fast-fail and bounded read; UTF-8 only; one subject per Sherlock/Maigret file; provenance keys frozen (`tool`, `tool_version`, `ingested_at`, `source_sha256`, `url`); tool version always null for current formats.

**Failures:** `IngestError` before any write for parse, size, encoding, missing subject, ambiguous case, empty/whitespace `--case`, or unknown tool. Write failure rolls back. CLI appends `Nothing was imported.`

Format contracts (headers, Claimed-only Maigret, Holehe booleans, Sherlock manifest rejection) are those in the behavioral spec.

## `ghost.investigate`

**Inputs:** investigation request, collector registry, config, optional LLM, optional progress callback.

**Outputs:** investigation result. Does not write SQLite. Does not write reports.

**Sources:** collectors, correlator, analyzer, summarizer.

**Limits:** concurrent collectors; explicit module list is opt-in and may include experimental names; default routing uses `enabled_modules`; unknown CLI module names dropped. `--no-ai` sets `use_ai=false` on the request and does not mutate config.

**Failures:** collector exception → finding `{error}` plus an `errors` entry; pipeline continues. Correlation/analysis/summary exceptions append to `errors`. The result status is still `completed` unless the caller aborts the process.

## Collectors

Registered names: `username`, `email`, `phone`, `domain`, `image`, `geolocation`, `social`, `darkweb`. Experimental set: `{social, darkweb}`.

Every collector receives `Config` (timeouts, user agent, optional keys) and HTTP/DNS/filesystem/subprocess ports. Collectors return findings only. They do not open SQLite, write reports, or read process globals.

### `ghost.collectors.protocol`

**Inputs:** target, input type, `Config`, I/O ports.

**Outputs:** finding dict.

**Sources:** defined per collector below.

**Limits:** honor timeout, concurrency, and User-Agent from `Config`.

**Failures:** return structured errors inside the finding or raise; the investigator converts raises to `{error}`.

### `ghost.collectors.username`

**Inputs:** username or email-like target.

**Outputs:** `username`, `platforms_checked` (70), `profiles`, `found_count`, `not_found_count`, `errors`, `sherlock`.

**Sources:** the 70 HTTP URL templates in the behavioral spec; optional local `sherlock` binary (`--print-found --timeout 15`).

**Limits:** strip whitespace; preserve case; if the target contains `@`, use the substring after the last `@`; per-platform redirect flag; Sherlock process wait 120s.

**Failures:** per-platform timeout/error entries; Sherlock missing → `{available: false, note: "sherlock not installed"}`.

### `ghost.collectors.email`

**Inputs:** email target.

**Outputs:** `email`, `validation`, `breaches`, `accounts`, `domain`, `gravatar`.

**Sources:** local format/provider/disposable tables; DNS MX; HIBP when keyed; Twitter/X and Spotify public probes; Hunter.io when keyed; WHOIS if importable; Gravatar.

**Limits:** email lowercased; Hunter related emails capped at 10.

**Failures:** per-section `{error}` objects; missing HIBP key → empty breaches and `api_available: false`; missing WHOIS → `whois_error`.

### `ghost.collectors.phone`

**Inputs:** phone target.

**Outputs:** parse fields plus `spam_check` and `social_media`.

**Sources:** `phonenumbers`; NumVerify-style public validate URL; HEAD `https://t.me/+<digits>` and `https://wa.me/<digits>`.

**Limits:** default country prefix `+1` when `+` is absent.

**Failures:** parse error → `{error, input}`; probe failures omitted from lists.

### `ghost.collectors.domain`

**Inputs:** domain or URL.

**Outputs:** `domain`, `whois`, `dns`, `subdomains`, `tech_stack`, `ssl`, `wayback`.

**Sources:** WHOIS if importable; DNS resolver; `https://crt.sh/?q=%.{domain}&output=json`; fixed common subdomain labels; `https://{domain}` homepage; TLS to port 443; Wayback available + CDX.

**Limits:** strip scheme and path; subdomain names must end with the domain and exclude `*`.

**Failures:** per-section `{error}`; DNS misses omitted.

### `ghost.collectors.image`

**Inputs:** local path or `http(s)` URL.

**Outputs:** `source`, `exif`, `reverse_search`, `faces`, `geolocation`, `hashes`.

**Sources:** local file or HTTP GET of the URL; exifread or Pillow; optional Google CSE; optional `face_recognition`; optional Nominatim.

**Limits:** reverse-search engine URLs only when the target is already a URL; Google matches capped at 10.

**Failures:** unloadable image → `{error: "Could not load image from ..."}`; missing face library → note and `face_count: null`.

### `ghost.collectors.geolocation`

**Inputs:** domain, host, or IPv4 target.

**Outputs:** `target`, `resolved_ip`, `geolocation`, `shodan`.

**Sources:** DNS A resolution; ipinfo when token set; `http://ip-api.com/json/{ip}`; Shodan when keyed.

**Limits:** Shodan services capped at 20; banner text truncated to 200 characters.

**Failures:** unresolved host → geolocation/shodan `{error: "No IP"}`; missing Shodan key → `{available: false, note: ...}`.

### `ghost.collectors.social` (experimental)

**Inputs:** username target. Runs only when explicitly requested.

**Outputs:** `username`, `platforms`, `profiles`, `total_found`.

**Sources:** Instagram, X/Twitter (API if bearer token), Reddit about.json, TikTok, GitHub API, LinkedIn existence check.

**Limits:** HTTP probes only; no new platforms.

**Failures:** per-platform `{found: false}` or `{error}`.

### `ghost.collectors.darkweb` (experimental)

**Inputs:** target string. Runs only when explicitly requested.

**Outputs:** `target`, `input_type`, `ahmia`, `breaches`, `pastes`, `dehashed`.

**Sources:** `https://ahmia.fi/search/`; HIBP when keyed; Google CSE paste queries when keyed; DeHashed stub only.

**Limits:** Ahmia results capped at 20; paste hits capped at 5 per query.

**Failures:** section `{error}` or empty lists; DeHashed always `{available: false, note: ...}`.

## `ghost.analyze`

**Inputs:** target, input type, findings, correlations, `Config`, `use_ai`.

**Outputs:** analysis dict with `risk_score`; summary string; correlations dict.

**Sources:** local heuristics; OpenAI chat completions when `use_ai` and `OPENAI_API_KEY` are set.

**Limits:** findings JSON truncated before LLM calls (analysis 10k chars, correlations 8k, summary 5k/3k). Heuristic empty-findings risk is `0.1`.

**Failures:** LLM/JSON errors fall back to heuristic summary or `{error: ...}` analysis objects. Missing key uses heuristics and a note.

## `ghost.report`

**Inputs:** investigation result or stored case; format; optional output path; layout; template directory.

**Outputs:** written file path.

**Sources:** case/result fields; `templates/report.html` when present; optional WeasyPrint.

**Limits:** default path requires a safe case id; PDF intermediate HTML stays in the output directory; link filter allows only `http`/`https` with a host.

**Failures:** unsafe id and no output path → `ValueError`. Missing WeasyPrint → return HTML path. Unknown format falls through to HTML.

JSON output always includes the frozen provenance key set: `generated_at`, `target`, `input_type`, `investigation_id`, `scope`, `authorized_use`, `modules_run`, `module_count`, `source_urls`, `source_url_count`, `module_errors`, `global_errors`.

## `ghost.doctor`

**Inputs:** runtime; live environ.

**Outputs:** list of checks and JSON summary `{ok, error_count, warning_count, checks}`.

**Sources:** SQLite open; live `GHOST_SECRET_KEY` / `GHOST_HOST` / `GHOST_API_TOKEN`; importlib package presence; `sherlock` on PATH; layout detail; optional warnings.

**Limits:** secret length 16 is doctor-only; loopback hosts `127.0.0.1`, `localhost`, `::1`; unset host is OK.

**Failures:** error-severity failures make `ok` false. Doctor does not start Flask and does not block CLI investigate. Unsupported `DATABASE_URL` is reported on the `database` check.

## `ghost.cli`

**Inputs:** argv, runtime, stdin for prompts.

**Outputs:** stdout/stderr, process exit code, report files, SQLite mutations for case/ingest commands.

**Sources:** runtime store, ingest, investigate, reporter, doctor.

**Limits:** commands `investigate`, `interactive`, `doctor`, `list`, `show`, `export`, `import`, `ingest`, `delete`. Case commands call `store.init()` except that doctor performs its own database check. Investigate writes a report only.

**Failures:** Click errors and non-zero exits listed in the behavioral spec. Malformed import/ingest writes nothing. Missing `completed_at` on import: `Invalid Ghost case file; missing: completed_at`. Unsupported `DATABASE_URL`: printed `ConfigError` text, exit 1, no traceback.

Console script: `ghost = ghost.cli:main`. `python -m ghost` uses the same `main`.

## `ghost.api`

**Inputs:** HTTP requests, runtime.

**Outputs:** JSON (or current Flask 404 HTML), status codes, background investigation threads.

**Sources:** runtime store and investigator.

**Limits:** token auth except `/api/health`; CORS localhost allow-list; in-memory rate limit; `authorized_use is True`; default list limit 50. `modules` must be a list of strings when present.

**Failures:** 401 unauthorized; 429 rate limit; 400 policy/target errors; 400 `modules must be a list of collector names` when `modules` is not a list of strings; 404 missing case; startup refusal without secret/token.

Running-map status overlay applies only while the worker thread is alive.

## `ghost.backend.server`

**Inputs:** process environ.

**Outputs:** bound Flask server.

**Sources:** `build_runtime`, `create_app`, Flask validation.

**Limits:** public entrypoint is `python -m ghost.backend.server`.

**Failures:** missing/insecure secret outside debug, empty API token, or unsupported `DATABASE_URL` → non-zero exit, no bind.
