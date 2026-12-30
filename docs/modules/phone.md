# Phone collector

The phone collector parses one number with `phonenumbers`. It strips spaces, hyphens, and parentheses. A number without a leading `+` is treated as a United States number.

A successful parse records international, national, and E.164 forms, validity, country code, carrier name, location description, time zones, and number type. An unparseable number returns an error payload and the original input.

The collector also attempts a public number-validation lookup and HEAD requests against Telegram and WhatsApp URL patterns. Those probes are best-effort. Signal has no public lookup and is skipped.

Findings from a successful parse include the formatted number fields plus `spam_check` and `social_media`.

This collector is on by default for phone inputs.

Tests use synthetic numbers. They do not call live carrier or messaging services.

## Inputs

One phone number. Spaces, hyphens, and parentheses are stripped. A number without `+` is treated as a United States number.

## Outputs

Parsed number fields, plus `spam_check` and `social_media`. An invalid number returns `error` and `input`.

## Sources

The `phonenumbers` library, a public number-validation lookup, and HEAD requests to Telegram and WhatsApp URL patterns.

## Limits

Signal has no public lookup. The collector does not add carrier APIs beyond the existing probes.

## Failure behavior

A parse failure returns an error payload. Network probe failures are skipped. The parsed fields still return when parsing succeeds.
