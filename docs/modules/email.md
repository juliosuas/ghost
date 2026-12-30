# Email collector

The email collector inspects one address. It lowercases and trims the target, then runs format and MX checks, breach lookup, account discovery, domain WHOIS, and a Gravatar lookup.

Format validation uses a regular expression. MX records come from DNS. The collector also labels common mail providers and a short list of disposable domains.

Breach lookup calls Have I Been Pwned when `HIBP_API_KEY` is set. Without that key, `breaches.api_available` is false and the breach list stays empty.

Account discovery probes a small set of public endpoints and, when `HUNTER_API_KEY` is set, Hunter.io domain search. Domain WHOIS runs when the `whois` package can answer. Gravatar uses the MD5 of the lowercased address.

Findings include `email`, `validation`, `breaches`, `accounts`, `domain`, and `gravatar`. Storage expects `findings.email.breaches` to be an object and `findings.email.breaches.breaches` to be a list of objects.

This collector is on by default for email inputs. Default email routing also runs the username collector on the same target.

Tests use synthetic addresses such as `demo_user@example.com`. They do not call live breach or mail APIs.
