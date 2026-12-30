# Collectors

Ghost collectors live in `ghost/modules/`. Each collector implements `async collect(target, input_type)` and returns a `CollectorResult`. `GhostInvestigator` stores `result.as_finding()` under the collector name.

Default investigations use `Config.enabled_modules`: username, email, phone, domain, image, and geolocation. Input-type routing is:

| Input type | Default collectors |
|---|---|
| username | username |
| email | email, username |
| phone | phone |
| domain | domain, geolocation |
| image | image |
| name | username |

Social and darkweb are experimental. They are off by default. Opt in with `--modules social` or `--modules darkweb`.

Tests use synthetic data only. Collector tests mock HTTP. The suite does not call live sites.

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
