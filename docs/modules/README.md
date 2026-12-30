# Collectors

Ghost collectors live in `ghost/modules/`. Each collector implements `async run(target, input_type)` and returns a findings dict. `GhostInvestigator` stores that dict under the collector name on the case.

Default investigations use `Config.enabled_modules`: username, email, phone, domain, image, and geolocation. Input-type routing is:

| Input type | Default collectors |
|---|---|
| username | username |
| email | email, username |
| phone | phone |
| domain | domain, geolocation |
| image | image |
| name | username |

Social and darkweb are experimental. They are off by default. They are not in `enabled_modules` and not in input-type routing. Opt in with `--modules social` or `--modules darkweb`, or by naming them in an explicit module list. An explicit list runs even when the collector is not in `enabled_modules`.

Tests use synthetic data only. Sample cases use `demo_user` and `*.example.com` URLs. Collector tests mock HTTP. Ingest tests read local fixtures under `tests/fixtures/ingest/`. The suite does not call live sites.

| Collector | Page | Default |
|---|---|---|
| Username | [username.md](username.md) | on |
| Email | [email.md](email.md) | on |
| Phone | [phone.md](phone.md) | on |
| Domain | [domain.md](domain.md) | on |
| Image | [image.md](image.md) | on |
| Geolocation | [geolocation.md](geolocation.md) | on |
| Social | [social.md](social.md) | experimental, off |
| Darkweb | [darkweb.md](darkweb.md) | experimental, off |
