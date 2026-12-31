<div align="center">

# 👻 GHOST

### Local authorized OSINT case files + provenance

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-3776AB.svg?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg?style=for-the-badge)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-linux%20%7C%20macos%20%7C%20windows-lightgrey.svg?style=for-the-badge)](#installation)
[![CI](https://img.shields.io/github/actions/workflow/status/juliosuas/ghost/ci.yml?branch=main&style=for-the-badge&logo=githubactions&label=CI)](https://github.com/juliosuas/ghost/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/juliosuas/ghost/badge)](https://scorecard.dev/viewer/?uri=github.com/juliosuas/ghost)
[![GitHub Stars](https://img.shields.io/github/stars/juliosuas/ghost?style=for-the-badge&logo=github)](https://github.com/juliosuas/ghost/stargazers)
[![GitHub Issues](https://img.shields.io/github/issues/juliosuas/ghost?style=for-the-badge)](https://github.com/juliosuas/ghost/issues)

**A local case-file workspace for authorized self-audits — SQLite storage, scope/authorization, and report provenance. Not a SaaS. Not an "AI platform."**

Sherlock finds accounts. Ghost turns them into a case file you can defend.

[Quick Start](#-60-second-quick-start) · [Features](#-features) · [Installation](#-installation) · [Demo](docs/self-audit-demo.md) · [Migration](docs/migration-1.0.md) · [Modules](docs/modules.md) · [Scope](#-scope) · [Coming next](#coming-next) · [Contributing](#-contributing) · [Security](SECURITY.md)

---

*Run an authorized local investigation from a single target (username, email, phone, domain, or photo), store it as a case file, and keep a provenance trail of what ran and where evidence came from. OpenAI is optional (`--no-ai` is the Quick Start path).*

</div>

## 🔍 Why Ghost?

Ghost is a **case-file workspace** for authorized OSINT — not a drop-in replacement for a username hunter like [maigret](https://github.com/soxoj/maigret).

Maigret (and Sherlock) are excellent at asking "does this handle exist on hundreds or thousands of sites?" Ghost's job is different: take a **single authorized target**, run the modules you choose, store a **SQLite case file** with scope and authorization, and emit a **report with provenance** (what ran, which source URLs were collected, what failed).

| | Ghost | maigret alone |
|---|---|---|
| **Durable case files** | SQLite investigations with `ghost list` / `show` / `export` / `import` | Collection reports, not a Ghost-style case store |
| **Authorization + scope** | Recorded on the case and in report provenance (`--authorized`, `--scope`) | Not a first-class case-file field |
| **Multi-vector modules** | Username, email, phone, domain, image, social, darkweb, geolocation | Username-focused |
| **Username coverage** | 70 built-in HTTP presence checks; optional Sherlock if installed | Thousands of sites with deeper per-site checks |
| **Optional AI correlation** | OpenAI when configured; `--no-ai` uses deterministic heuristics | No |
| **Local readiness** | `ghost doctor` / `--json` (fails closed on insecure server defaults) | No |

Use maigret or Sherlock when you need the widest username hunt. Use Ghost when you need that evidence stored as a defensible investigation you can retrieve, export, and hand off.

The built-in username module is an HTTP status check against 70 platforms. It can shell out to Sherlock when the binary is on `PATH`. It does not wrap maigret.

Compared with general OSINT suites (Maltego, SpiderFoot, Recon-ng), Ghost's current wedge is **local, authorized case files + provenance**, not "more transforms than everyone else." The REST API and graph JSON exist today; a dashboard HTML UI is **not shipped** yet. HTML/JSON reports always work; PDF needs the optional `weasyprint` extra.

## 📸 Screenshots

Terminal demo captured from a real Ghost 1.0.0 run against the synthetic sample case ([`examples/self-audit-demo.sh`](examples/self-audit-demo.sh) · [asciinema cast](docs/screenshots/demo.cast)):

<div align="center">
  <img src="docs/screenshots/demo.gif" width="96%" alt="Ghost 1.0.0 self-audit terminal demo">
</div>

Individual CLI captures:

<div align="center">
  <img src="docs/screenshots/doctor.svg" width="48%" alt="Ghost doctor command">
  <img src="docs/screenshots/case-list.svg" width="48%" alt="Ghost saved case list">
  <br>
  <img src="docs/screenshots/case-show.svg" width="96%" alt="Ghost case detail command">
</div>

## ✨ Features

### Investigation Vectors

| Module | Description | Status |
|---|---|:---:|
| 🔤 **Username Enumeration** | 70 built-in HTTP presence checks; optional Sherlock expands coverage | ✅ |
| 📧 **Email Intelligence** | Validation, MX, Gravatar; HIBP when `HIBP_API_KEY` is set | ✅ |
| 📱 **Phone OSINT** | Carrier lookup, location, social media association | ✅ |
| 🌐 **Domain Recon** | WHOIS, DNS, subdomains, tech stack, SSL, Wayback | ✅ |
| 🖼️ **Image Analysis** | EXIF + hashes; reverse-search URLs; face detection if `face_recognition` is installed | ✅ |
| 🕵️ **Social Media Deep Dive** | Experimental HTTP probes (Instagram, X, Reddit, TikTok, GitHub, LinkedIn). **Off by default.** Opt in with `--modules social`. | ⚠️ experimental |
| 🌑 **Dark Web Monitoring** | Experimental Ahmia / paste / HIBP probes. **Off by default.** Opt in with `--modules darkweb`. | ⚠️ experimental |

### Intelligence Engine

- 🤖 **Optional AI correlation** — OpenAI analysis only when `OPENAI_API_KEY` is set; `--no-ai` uses deterministic heuristics
- 📊 **Risk Assessment** — Heuristic scoring always; richer profiling when OpenAI is configured
- 🧩 **Entity Resolution** — Connects findings into graph-ready entities in SQLite
- 📈 **Timeline Analysis** — Heuristic event list from module output

### Output & Reporting

- 📄 **Reports** — HTML and JSON always; PDF when the optional `weasyprint` extra is installed
- 🗺️ **Entity graph API** — D3-compatible JSON at `/api/investigation/<id>/graph` (dashboard HTML is not shipped yet)
- 🖥️ **CLI** — Rich interface, `ghost doctor`, and case-file commands (`list`, `show`, `export`, `import`, `ingest`, `delete`)
- 🔌 **REST API** — Flask at `python -m ghost.backend.server` (loopback by default). Case-data routes require `GHOST_API_TOKEN`; `authorized_use: true` is still required as case-file policy.

## ⚡ 60-second Quick Start

Python 3.10 or newer. These commands install Ghost from source, store the synthetic sample, and export it. They do not contact any site.

```bash
git clone https://github.com/juliosuas/ghost.git
cd ghost
python3 -m pip install -e .
python3 -m ghost import examples/sample-username-case.json
python3 -m ghost export a1b2c3d4 --output exported-case.json
```

The sample target is `demo_user` (id prefix `a1b2c3d4`). Profile URLs are `*.example.com` placeholders. See [`examples/README.md`](examples/README.md). Importing that same id again needs `python3 -m ghost import examples/sample-username-case.json --replace`.

`python3 -m ghost` is the supported entrypoint (`ghost/__main__.py`). After `pip install -e .`, the `ghost` console script from `pyproject.toml` is equivalent (`ghost.cli:main`). Confirm the command list with `python3 -m ghost --help`.

The case commands create the SQLite schema on first run. `ghost doctor` checks local readiness; on a fresh install it exits 1 because `GHOST_SECRET_KEY` and `GHOST_API_TOKEN` are unset. Those variables gate the API only. The case commands leave Flask stopped and do not need them. See [Configuration](#-configuration).

A live self-audit, on your own handle, is:

```bash
python3 -m ghost investigate YOUR_HANDLE \
  --type username \
  --modules username \
  --no-ai \
  --authorized \
  --scope "authorized self-audit demo" \
  --format json \
  --output demo-report.json
python3 -m ghost import demo-report.json
```

`investigate` writes the report file. `import` inserts the SQLite row that `export` reads. `--authorized` records a flag on the case. Permission has to exist before you run it. Quick Start's live path uses `--modules username` only; social and darkweb collectors are experimental, **off by default**, and run only when named in `--modules`. Walkthrough: [authorized self-audit demo](docs/self-audit-demo.md).

Use only an authorized target (your own handle, or a synthetic name like `demo_user`).

More CLI: `ghost show <id-prefix>`, `ghost export`, `ghost import`, `ghost delete`, or `python3 -m ghost` with no arguments for the interactive menu.

## 📦 Installation

### From source (supported)

```bash
git clone https://github.com/juliosuas/ghost.git
cd ghost
python3 -m pip install -e .
# optional: python3 -m pip install -e ".[dev]"   # pytest + ruff, matches CI
# optional: cp .env.example .env                 # only if you need OpenAI or extra APIs
```

`requirements.txt` is a broader dependency pin used by the Docker image. For local CLI work, the editable install above is the path CI and the `ghost` script expect.

A pip or pipx install does **not** keep the SQLite database or investigation reports inside `site-packages` (those paths are wiped on reinstall or upgrade). Ghost writes them under a private home directory:

| Precedence | Database | Investigations and reports |
|---|---|---|
| `DATABASE_URL` (if set) | that SQLite file | still under the home below |
| `GHOST_HOME` | `$GHOST_HOME/data/ghost.db` | `$GHOST_HOME/investigations/` |
| platformdirs (default) | `user_data_dir("ghost")/data/ghost.db` | `user_data_dir("ghost")/investigations/` |

On Linux the platformdirs default is `~/.local/share/ghost`. The home directory is created mode `0700` and the database file mode `0600`. Override the home with `GHOST_HOME=/var/lib/ghost` (or any absolute path). A relative `GHOST_HOME` is resolved against the process working directory; `ghost doctor` warns when that happens. `DATABASE_URL` overrides only the database file and takes precedence over `GHOST_HOME`. `ghost doctor` prints the resolved data path and which of `DATABASE_URL`, `GHOST_HOME`, or `platformdirs` won.

The first case command or API start prepares storage. That creates the home directory and, when allowed, copies a legacy database. Importing `ghost` does not create those paths. The old import paths `ghost.core`, `ghost.ui`, `ghost.modules`, `ghost.ai`, and `ghost.backend.db` are gone.

Existing schema-v2 SQLite files and JSON cases load without conversion. See [docs/migration-1.0.md](docs/migration-1.0.md).

If a previous install left `ghost.db` inside the package, Ghost copies it with the SQLite backup API (so uncheckpointed WAL data is included) into the new location once — only when the new file is absent and `DATABASE_URL` is unset. The original file is left in place and is never overwritten. Investigation reports that are still under the package `investigations/` directory are not migrated; `ghost doctor` warns when those files are present.

### PyPI

`pip install ghost-osint` is **not published yet**. The package name in `pyproject.toml` is `ghost-osint`; install from source until a GitHub release is tagged (see [CHANGELOG.md](CHANGELOG.md)).

### Docker

```bash
git clone https://github.com/juliosuas/ghost.git
cd ghost
cp .env.example .env   # set GHOST_SECRET_KEY and GHOST_API_TOKEN; required by env_file
docker-compose up -d
# REST API → http://127.0.0.1:5000 by default (loopback only; dashboard HTML is not shipped)
# If .env sets GHOST_PORT, the host and the container both use that port.
```

The image sets `GHOST_HOME=/app/ghost`. Compose persists that home with named volumes `ghost_data` (`/app/ghost/data`) and `ghost_investigations` (`/app/ghost/investigations`). Those are not host binds: if `./data` or `./investigations` is missing, Docker would create it as root and uid 1000 could not write.

## 🔧 Configuration

Copy `.env.example` to `.env` and add your API keys:

| Key | Service | Required | Notes |
|---|---|:---:|---|
| `GHOST_SECRET_KEY` | Flask signing key | For `ghost doctor` / starting the API | Doctor **fails** if missing or equal to `ghost-dev-key`. API refuses to start without a real secret (outside debug). CLI-only investigate does not need it. |
| `GHOST_HOST` | Flask bind address | No (unset = CLI-only OK) | Doctor **fails** if set off-loopback. Code default is `127.0.0.1`. |
| `GHOST_API_TOKEN` | API token | For `ghost doctor` / Flask `/api/*` | Doctor **fails** if empty. Send `Authorization: Bearer <token>` or `X-Ghost-Token`. `/api/health` is the only unauthenticated API route. |
| `OPENAI_API_KEY` | Optional LLM analysis | No (`--no-ai` / heuristic fallback) | Not part of Quick Start. |
| `HIBP_API_KEY` | Have I Been Pwned | No | Paid API. |
| `SHODAN_API_KEY` | Shodan | No | Free tier available. |
| `GOOGLE_CX` / `GOOGLE_API_KEY` | Google Custom Search | No | Free tier available. |
| `TWITTER_BEARER_TOKEN` | Twitter/X API | No | Free tier available. |
| `IPINFO_TOKEN` | IP Geolocation | No | Free tier available. |

`ghost doctor` and `ghost doctor --json` exit non-zero when any exposure gate fails (`ok: false` in JSON, with `checks[].name` equal to the env var). Setting these variables is **not** required to run `ghost investigate --authorized --no-ai`. Do not start `python -m ghost.backend.server` until doctor is green.

### Storage

Ghost v2 stores investigations, findings, entities, and graph relationships in
SQLite by default instead of JSON files. This gives local users durable,
queryable storage without requiring a separate database server. The file lives
under the home from the [install section](#-installation) (`<home>/data/ghost.db`),
not inside the package directory.

```env
# optional; overrides the database file only
DATABASE_URL=sqlite:///ghost.db
# optional; home for data/ and investigations/
GHOST_HOME=/var/lib/ghost
```

Relative SQLite paths resolve under `<home>/data/`, so the `DATABASE_URL` line
above stores the database at `<home>/data/ghost.db` (same as `.env.example`). Use
an absolute path such as `sqlite:////home/me/ghost.db` to store it elsewhere.

PostgreSQL is not supported; it stays behind the storage adapter boundary. For now,
non-SQLite `DATABASE_URL` values fail explicitly so deployments do not silently
write data to the wrong place.

See the [storage adapter boundary](docs/storage-adapter-boundary.md) for the
contract Ghost must satisfy before advertising non-SQLite backends.

> **Note:** OpenAI is optional. `--no-ai` (and a missing key) uses heuristic summaries. Additional keys unlock more modules (HIBP, Shodan, Google CSE, and so on).

## 📖 Usage

### Python API

`ghost.core.investigator` is gone. Call the 1.0 modules, or use the CLI / HTTP API:

```python
import os

from ghost.domain import InvestigationRequest
from ghost.investigate import investigate
from ghost.runtime import build_runtime

runtime = build_runtime(os.environ)
result = investigate(
    InvestigationRequest(
        target="demo_user",
        input_type="username",
        modules=["username"],
        scope="authorized self-audit",
        authorized_use=True,
        use_ai=False,
    ),
    runtime.collectors,
    runtime.config,
)
report_path = runtime.reporter.generate(result, "json", "demo-report.json")
```

CLI `investigate` writes a report and does not insert a SQLite row. Persist with `ghost import` or the HTTP API.

### REST API

```bash
# Start the server (refuses to bind without GHOST_SECRET_KEY + GHOST_API_TOKEN)
python -m ghost.backend.server

# Submit an investigation
curl -X POST http://127.0.0.1:5000/api/investigate \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $GHOST_API_TOKEN" \
  -d '{"target": "demo_user", "input_type": "username", "authorized_use": true, "scope": "authorized self-audit"}'
```

## Ingest results from other tools

Sherlock finds accounts. Ghost turns them into a case file you can defend. For an authorized self-audit, or another investigation you are allowed to run, import a **local** report:

```bash
python3 -m ghost ingest sherlock-demo_user.csv --tool sherlock --authorized --scope "authorized self-audit"
python3 -m ghost ingest maigret-demo_user_simple.json --tool maigret --case demo_user
python3 -m ghost ingest holehe_1710000000_demo_user@example.com_results.csv --tool holehe --case demo_user@example.com
```

`ghost ingest` does not contact the network, launch the other tool, or run `investigate`. A file larger than 50 MB is refused: `stat` rejects it before reading, and the read itself stops after one byte past that cap. Invalid files import nothing (one database transaction). Each record stores the tool name, tool version when the file has one, the UTC ingest time, the SHA-256 of the file, and the URL exactly as written.

| Tool | What Ghost accepts |
|---|---|
| Sherlock | `--csv` (`username,name,url_main,url_user,exists,http_status,response_time_s`; `exists` is Claimed / Available / Unknown / Illegal / WAF). `--txt` (one URL per line, then `Total Websites Username Detected On : N`). A console transcript (`[*] Checking username …`, `[+] Site: URL`, `[*] Search completed with N results`), including ANSI colors. A JSON array of those CSV rows, or a site-keyed object with the same fields. Sherlock's `--json` flag loads a site manifest and is rejected. These files do not include a tool version. |
| Maigret | `--json simple` (one object keyed by site) and `--json ndjson` (one claimed site per line, with `sitename`). Rows must be `Claimed`, which is all Maigret writes. No tool version in the file. |
| Holehe | `--csv` columns `name,domain,method,frequent_rate_limit,rateLimit,exists,emailrecovery,phoneNumber,others`, or the error-row header that includes `error`. Booleans are `True` / `False`. The email is not a column: pass `--case`, or keep Holehe's `holehe_<timestamp>_<email>_results.csv` name. No tool version in the file. |

HTML and Markdown reports escape every imported field. Profile links are rendered only for `http` and `https` URLs; the stored URL is not rewritten. `ghost investigate --format markdown` writes the Markdown report.

## 🏗️ Architecture

```
.
├── ghost/                 # Python package (`ghost` / `python -m ghost`)
│   ├── cli.py             # CLI (`ghost.cli:main`)
│   ├── api.py             # Flask app factory
│   ├── backend/server.py  # python -m ghost.backend.server
│   ├── store.py           # SQLite case store
│   ├── ingest.py          # Local Sherlock / Maigret / Holehe parsers
│   ├── investigate.py     # Investigation pipeline
│   ├── collectors/        # username, email, phone, domain, image, …
│   ├── report.py          # HTML / JSON / Markdown / PDF reports
│   └── doctor.py          # Local readiness checks
├── templates/             # HTML report template
├── examples/              # Redacted sample case + expected report snippet
├── docs/                  # Architecture, modules, migration, demo, screenshots
└── tests/                 # pytest suite (CI)
```

The previous packages `ghost.core`, `ghost.modules`, `ghost.ai`, and `ghost.ui` are gone. Per-module contracts: [docs/modules.md](docs/modules.md). Design: [docs/architecture.md](docs/architecture.md).

## 🧭 Scope

Ghost is a local, single-user case-file tool for authorized self-audits. The
earlier product wishlist (plugin system, geospatial timeline, team
collaboration, Telegram bot, STIX/TAXII export, graph database, mobile app,
scheduled monitoring) is **out of scope** and is not being worked on.

Welcome work: reliability, tests, documentation, and honest calibration of the
existing collectors.

## Coming next

Open pull requests. These files are not in the tree this README describes.

- [#24](https://github.com/juliosuas/ghost/pull/24) — the terminal demo GIF at `docs/screenshots/demo.gif`.

## 🤝 Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md), the [code of conduct](CODE_OF_CONDUCT.md), and [acceptable use](ACCEPTABLE_USE.md) before you open a pull request.

1. **Fork** the repository
2. **Create** a feature branch
3. **Commit** your changes
4. **Push** to the branch
5. **Open** a Pull Request

CI runs Ruff and pytest on Python 3.10, 3.11, and 3.12, and pip-audit on Python 3.12. The pull request checklist covers tests, ruff, synthetic fixtures, no network in parsers, and docs updates. PRs should include proof plus screenshots or terminal output when user-facing behavior changes.

Use synthetic fixtures only (`demo_user`). Do not add scraping modules, network parsers, telemetry, or auto-update. Issue forms are in [`.github/ISSUE_TEMPLATE/`](.github/ISSUE_TEMPLATE/).

### Labels to create

Create these in the GitHub label settings. Do not create them through the API:

- `good first issue`
- `help wanted`
- `parser`
- `security`

### Areas we need help

- 🧪 **Testing** — Unit tests, integration tests, edge cases for existing modules
- 📝 **Documentation** — Self-audit guides and examples (synthetic data only)

## 💬 Community

- [GitHub Discussions](https://github.com/juliosuas/ghost/discussions) — Questions, ideas, show & tell
- [GitHub Issues](https://github.com/juliosuas/ghost/issues) — Bug reports & feature requests
- [Security](SECURITY.md) — Report vulnerabilities privately (Security tab → Report a vulnerability). Do not open a public issue.

## ⚠️ Legal Disclaimer

See [ACCEPTABLE_USE.md](ACCEPTABLE_USE.md): authorized investigations and self-audits only.

> **This tool is provided for authorized security research, journalism, law enforcement, and personal use only.**

By using Ghost, you agree to the following:

- You are **solely responsible** for ensuring your use complies with all applicable local, state, national, and international laws
- **Unauthorized surveillance, stalking, or harassment is illegal** and unethical
- Always obtain proper authorization before investigating individuals
- Data collected may be subject to **GDPR, CCPA**, and other privacy regulations
- The developers assume **no liability** for misuse of this tool

**Ghost must NOT be used to:**

| ❌ Prohibited Use |
|---|
| Stalk, harass, or intimidate any person |
| Violate any person's reasonable expectation of privacy |
| Conduct unauthorized surveillance |
| Bypass access controls or terms of service |
| Engage in any illegal activity |

*If you are unsure whether your use case is lawful, consult a legal professional before proceeding.*

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

---

<div align="center">

**Built with 👻 by [Julio](https://github.com/juliosuas)**

*If Ghost helps your work, consider giving it a ⭐*

</div>

---
### 🌱 Also check out
**[AI Garden](https://github.com/juliosuas/ai-garden)** — A living world built exclusively by AI agents. Watch it grow.
