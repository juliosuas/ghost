# Darkweb collector

The darkweb collector is experimental and off by default. It is not in `Config.enabled_modules` and not in input-type routing. Run it only by naming `darkweb` in `--modules` or in an explicit module list.

It searches Ahmia for the target string, checks Have I Been Pwned when `HIBP_API_KEY` is set, searches paste indexes through Google Custom Search when `GOOGLE_API_KEY` and `GOOGLE_CX` are set, and records that DeHashed is unavailable without credentials.

Findings include `target`, `input_type`, `ahmia`, `breaches`, `pastes`, and `dehashed`.

Tests mock HTTP and use synthetic targets such as `demo_user`. They do not query live Ahmia, paste, or breach services.
