# Social collector

The social collector is experimental and off by default. It is not in `Config.enabled_modules` and not in input-type routing. Run it only by naming `social` in `--modules` or in an explicit module list.

It treats the target as a username. If the target contains `@`, it uses the part after the last `@`. It then probes Instagram, X, Reddit, TikTok, GitHub, and LinkedIn.

X uses the Twitter API when `TWITTER_BEARER_TOKEN` is set, and otherwise checks whether `https://x.com/<username>` returns HTTP 200. Reddit and GitHub use their public JSON APIs. Instagram, TikTok, and LinkedIn are HTTP existence checks.

Findings include `username`, `platforms`, `profiles`, and `total_found`. Each found profile stores platform, username, URL, and any public fields the probe returned.

Tests mock HTTP and use synthetic handles such as `demo_user`. They do not call live social sites.

## Inputs

A username. If the target contains `@`, the collector uses the text after the last `@`.

## Outputs

`username`, `platforms`, `profiles`, `total_found`.

## Sources

Instagram, X, Reddit, TikTok, GitHub, and LinkedIn. X uses the Twitter API when `TWITTER_BEARER_TOKEN` is set.

## Limits

This collector is experimental and off by default. It does not add platforms.

## Failure behavior

A platform error is stored on that platform. The other platforms still run.
