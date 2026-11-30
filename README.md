# Ghost

**Sherlock finds accounts. Ghost turns them into a case file you can defend.**

The evidence and case-file layer for authorized OSINT and self-audits. One local SQLite case, a recorded scope, and a provenance block on the report.

[![CI](https://img.shields.io/github/actions/workflow/status/juliosuas/ghost/ci.yml?branch=main&label=CI)](https://github.com/juliosuas/ghost/actions/workflows/ci.yml)
[![Python 3.10 | 3.11 | 3.12](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-3776AB?logo=python&logoColor=white)](https://github.com/juliosuas/ghost/blob/main/.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/juliosuas/ghost)](LICENSE)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/juliosuas/ghost/badge)](https://scorecard.dev/viewer/?uri=github.com/juliosuas/ghost)

[Quick start](#quick-start) · [Why Ghost](#why-ghost) · [Comparison](#ghost-next-to-sherlock-and-maigret) · [Ingest](#ingest-results-from-other-tools) · [Coming next](#coming-next) · [Ethics and scope](#ethics-and-scope) · [Contributing](#contributing) · [Security](SECURITY.md)

<p align="center">
  <img src="docs/screenshots/demo.gif" width="90%" alt="Ghost importing, listing, showing, and exporting a synthetic case file">
</p>

The GIF is the synthetic sample case: `import`, `list`, `show`, `export`. No live lookups. It lands with [#24](https://github.com/juliosuas/ghost/pull/24) at `docs/screenshots/demo.gif`. Until that pull request merges, the image above is not in this branch.

## Quick start

Python 3.10 or newer. These three commands install Ghost from the default branch, store the synthetic sample, and export it. They do not contact any site.

```bash
pipx install git+https://github.com/juliosuas/ghost
curl -fsSL -o demo-case.json https://raw.githubusercontent.com/juliosuas/ghost/main/examples/sample-username-case.json && ghost import demo-case.json
ghost export a1b2c3d4 --output exported-case.json
```

The sample target is `demo_user` (id prefix `a1b2c3d4`). Profile URLs are `*.example.com` placeholders. See [`examples/README.md`](examples/README.md). Importing that same id again needs `ghost import demo-case.json --replace`.

The case commands create the SQLite schema on first run. `ghost doctor` checks local readiness; on a fresh install it exits 1 because `GHOST_SECRET_KEY` and `GHOST_API_TOKEN` are unset. Those variables gate the API only. The case commands leave Flask stopped and do not need them.

A live self-audit, on your own handle, is `ghost investigate YOUR_HANDLE --type username --modules username --no-ai --authorized --scope "authorized self-audit demo" --format json --output demo-report.json`, then `ghost import demo-report.json`. `investigate` writes the report file. `import` inserts the SQLite row that `export` reads. `--authorized` records a flag on the case. Permission has to exist before you run it. Walkthrough: [authorized self-audit demo](docs/self-audit-demo.md).

Ghost keeps the database and reports outside the installed package, so a `pipx` reinstall or upgrade does not remove them:

| Precedence | Database | Investigations and reports |
|---|---|---|
| `DATABASE_URL` (if set) | that SQLite file | still under the home below |
| `GHOST_HOME` | `$GHOST_HOME/data/ghost.db` | `$GHOST_HOME/investigations/` |
| platformdirs (default) | `user_data_dir("ghost")/data/ghost.db` | `user_data_dir("ghost")/investigations/` |

On Linux the platformdirs default is `~/.local/share/ghost`. The home directory is created mode `0700` and the database file mode `0600`. A relative `GHOST_HOME` is resolved against the working directory, and `ghost doctor` warns when that happens. `ghost doctor` prints the resolved data path and which of `DATABASE_URL`, `GHOST_HOME`, or platformdirs won. A `ghost.db` left inside the package by an older install is copied once with the SQLite backup API (WAL data included), only when the new file is absent and `DATABASE_URL` is unset. The original is never overwritten. Reports still under the package `investigations/` directory are not migrated; `ghost doctor` warns about them.

With Docker, `docker compose up -d --build` serves the REST API on `http://127.0.0.1:5000` (loopback only; if `.env` sets `GHOST_PORT`, the host and the container both use that port). The image sets `GHOST_HOME=/app/ghost`, and Compose persists it on the named volumes `ghost_data` (`/app/ghost/data`) and `ghost_investigations` (`/app/ghost/investigations`). Those are not host binds: if `./data` or `./investigations` is missing, Docker would create it as root and uid 1000 could not write.

There is no PyPI release. The name in `pyproject.toml` is `ghost-osint`.

## Why Ghost

- **Provenance.** HTML and JSON reports include a provenance block: generation time, target, input type, case id, scope, `authorized_use`, modules that ran, the http(s) source URLs taken from findings, and module or global errors.
- **sha256 on image bytes.** The image module stores md5 and sha256 of the file it loaded, next to EXIF when that can be read. `ghost ingest` stores the SHA-256 of each imported Sherlock, Maigret, or Holehe file.
- **Exports.** `ghost export` writes one saved case as JSON. `ghost import` loads it back. Reports are HTML and JSON. PDF is written when the optional `weasyprint` extra is installed; otherwise the HTML report is the file you get.
- **Local-first.** Cases live in SQLite on the machine that runs Ghost. `--no-ai` skips OpenAI and uses the heuristic summary. The Flask API binds to `127.0.0.1` and requires `GHOST_API_TOKEN` on case routes. The shipped HTML is the investigation report. Version 0.1.0.

## Ghost next to Sherlock and Maigret

[Sherlock](https://github.com/sherlock-project/sherlock) and [Maigret](https://github.com/soxoj/maigret) are the username hunters. Ghost is the case file you keep after a hunt you were allowed to run. Use them for coverage. Use Ghost when you need the result stored with scope, authorization, and a report you can hand someone.

| | Sherlock or Maigret | What Ghost adds |
|---|---|---|
| **Finding accounts** | Sherlock's README describes 400+ social networks and a text file per username (CSV and XLSX optional). Maigret's README describes about 5,900 sites, a default run of the top 500, profile details, and HTML, JSON, PDF, CSV, and other reports. | 70 built-in HTTP presence checks. If a `sherlock` binary is on `PATH`, the username module also runs it. Ghost does not call Maigret. |
| **What you keep** | The tool's own report files. | A SQLite case with target, scope, and `authorized_use`, then `ghost list`, `show`, `export`, and `import`. `investigate` writes the report file; `import` is what inserts the row. The API can insert a row too, and it requires `authorized_use: true`. |
| **Provenance** | You keep the output those tools already write. | The HTML/JSON report adds the provenance block described above, including source URLs and errors. |
| **Other targets** | Username. [Holehe](https://github.com/megadose/holehe) is the separate email-to-account check. | Email, phone, domain, image, and geolocation modules. Social and darkweb collectors stay off unless you pass `--modules social` or `--modules darkweb`. |

## Ingest results from other tools

For an authorized self-audit, or another investigation you are allowed to run, import a **local** report:

```bash
ghost ingest sherlock-demo_user.csv --tool sherlock --authorized --scope "authorized self-audit"
ghost ingest maigret-demo_user_simple.json --tool maigret --case demo_user
ghost ingest holehe_1710000000_demo_user@example.com_results.csv --tool holehe --case demo_user@example.com
```

`ghost ingest` does not contact the network, launch the other tool, or run `investigate`. A file larger than 50 MB is refused: `stat` rejects it before reading, and the read itself stops after one byte past that cap. Invalid files import nothing (one database transaction). Each record stores the tool name, tool version when the file has one, the UTC ingest time, the SHA-256 of the file, and the URL exactly as written.

| Tool | What Ghost accepts |
|---|---|
| Sherlock | `--csv` (`username,name,url_main,url_user,exists,http_status,response_time_s`; `exists` is Claimed / Available / Unknown / Illegal / WAF). `--txt` (one URL per line, then `Total Websites Username Detected On : N`). A console transcript (`[*] Checking username …`, `[+] Site: URL`, `[*] Search completed with N results`), including ANSI colors. A JSON array of those CSV rows, or a site-keyed object with the same fields. Sherlock's `--json` flag loads a site manifest and is rejected. These files do not include a tool version. |
| Maigret | `--json simple` (one object keyed by site) and `--json ndjson` (one claimed site per line, with `sitename`). Rows must be `Claimed`, which is all Maigret writes. No tool version in the file. |
| Holehe | `--csv` columns `name,domain,method,frequent_rate_limit,rateLimit,exists,emailrecovery,phoneNumber,others`, or the error-row header that includes `error`. Booleans are `True` / `False`. The email is not a column: pass `--case`, or keep Holehe's `holehe_<timestamp>_<email>_results.csv` name. No tool version in the file. |

HTML and Markdown reports escape every imported field. Profile links are rendered only for `http` and `https` URLs; the stored URL is not rewritten. `ghost investigate --format markdown` writes the Markdown report.

## Coming next

Open pull requests. These files are not in the tree this README describes.

- [#24](https://github.com/juliosuas/ghost/pull/24) — the terminal demo GIF at `docs/screenshots/demo.gif`.

## Ethics and scope

Ghost is for authorized security research, journalism, law enforcement, and self-audits. You are responsible for complying with the law where you run it. Unauthorized surveillance, stalking, and harassment are illegal.

The quick start uses synthetic data only. A live `ghost investigate` sends HTTP requests to the sites in the username list (70 built-in checks, and Sherlock too when that binary is installed). Run it on your own accounts, or on a target you have permission to audit.

This is a local, single-user case file (0.1.0, alpha). Out of scope: a plugin system, geospatial timeline, team collaboration, a Telegram bot, STIX/TAXII export, a graph database, a mobile app, and scheduled monitoring. PostgreSQL is not supported; non-SQLite `DATABASE_URL` values fail explicitly. The contract is the [storage adapter boundary](docs/storage-adapter-boundary.md).

Welcome work: reliability, tests, documentation, and honest calibration of the collectors that already exist.

## Contributing

CI runs Ruff and pytest on Python 3.10, 3.11, and 3.12, and pip-audit on Python 3.12. PRs should include proof plus screenshots or terminal output when user-facing behavior changes.

```bash
git clone https://github.com/juliosuas/ghost.git
cd ghost
python3 -m pip install -e ".[dev]"
python3 -m pytest -q
```

- [Issue templates](.github/ISSUE_TEMPLATE/) for bugs, docs questions, and good first issues
- [Pull request template](.github/pull_request_template.md)
- [Authorized self-audit demo](docs/self-audit-demo.md)
- [Synthetic samples](examples/README.md)
- [Storage adapter boundary](docs/storage-adapter-boundary.md)

Leave private target data out of issues and pull requests. Report vulnerabilities privately through [SECURITY.md](SECURITY.md) (Security tab → Report a vulnerability). Do not open a public issue.

## License

MIT. See [LICENSE](LICENSE).
