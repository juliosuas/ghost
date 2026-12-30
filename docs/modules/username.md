# Username collector

The username collector checks whether a handle is present on 70 built-in platforms. Each check is an HTTP GET against a profile URL template. A match is the expected status code for that platform. Some platforms follow redirects.

The collector strips surrounding whitespace and keeps the original casing. If the target contains `@`, it uses the part after the last `@`.

When the `sherlock` binary is on `PATH`, the collector also runs Sherlock for extra coverage. If Sherlock is missing, findings record `available: false` and the built-in checks still run.

Findings include `username`, `platforms_checked`, `profiles`, `found_count`, `not_found_count`, `errors`, and `sherlock`. Each found profile stores `platform`, `url`, and the HTTP `status`.

This collector is on by default for username, email, and name inputs.

Tests mock HTTP and do not contact live sites. The sample case `examples/sample-username-case.json` uses `demo_user` and `*.example.com` URLs.

## Inputs

A username string. Surrounding whitespace is stripped. Casing is kept. If the string contains `@`, the collector uses the text after the last `@`.

## Outputs

`username`, `platforms_checked`, `profiles`, `found_count`, `not_found_count`, `errors`, `sherlock`.

## Sources

Built-in HTTP profile URLs listed in `PLATFORMS`. Optional local `sherlock` binary when it is on `PATH`.

## Limits

Presence is inferred from an expected HTTP status. The collector does not log in, scrape private pages, or add platforms beyond the built-in list and optional Sherlock.

## Failure behavior

A platform timeout or request error is recorded in `errors` and the other platforms still run. A missing Sherlock binary sets `sherlock.available` to false. The collector still returns the built-in results.
