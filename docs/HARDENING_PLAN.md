# Hardening plan (historical)

This note translates the September 2026 planning record. The dated deadline and the Express priority note are historical. The product constraints below still apply.

## Verdict

Ghost is viable only as a local open-source case-file tool for authorized self-audits:

- CLI, SQLite, a report with provenance, and `ghost doctor`
- A local Flask API bound to loopback and protected by a token

Ghost is not a hosted product, a SaaS, a marketplace, or an "AI platform."

## Non-goals

These stay out of scope:

- Spend, DNS, domains, hosting, or cloud deploy
- A real dashboard, plugin system, Telegram bot, mobile app, or continuous monitoring
- Publishing to PyPI as a goal of the hardening work
- New OSINT modules, new platforms, or deeper social and dark-web collection
- A graph database or STIX/TAXII export

## What the hardening work required

1. An honest README that does not market Ghost as an AI platform
2. `ghost doctor` fails on insecure defaults for secret, host, and token
3. A frozen provenance contract for the self-audit report
4. `social` and `darkweb` stay experimental and off by default
5. API token auth, bind `127.0.0.1`, and a non-root Docker image
6. One dependency manifest when time allows

## Security holes that the hardening closed

The September inspection found:

- Flask case routes had no token. Anyone who could reach the port could read every case file.
- CORS allowed any origin.
- The default bind was `0.0.0.0`.
- `GHOST_SECRET_KEY` defaulted to `ghost-dev-key`, and Flask never assigned `app.secret_key`.
- `GHOST_API_TOKEN` did not exist.
- Rate-limit settings were unused.
- The Docker image ran as root, the healthcheck used `curl`, and `/api/health` did not exist.
- The Compose volume did not match the database path the code wrote.
- The dashboard HTML file did not exist.

Doctor checked SQLite, optional keys, imports, Sherlock, and enabled modules. It did not check secret, host, or token.

## Collector policy

Default enabled modules must not include `social` or `darkweb`. Username, email, and name routing must not start those collectors unless the operator names them.

Ghost 1.0.0 keeps that posture. See [ARCHITECTURE.md](ARCHITECTURE.md), [MIGRATION.md](MIGRATION.md), and [SECURITY.md](../SECURITY.md).
