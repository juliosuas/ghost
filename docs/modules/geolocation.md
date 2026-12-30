# Geolocation collector

The geolocation collector resolves a target to an IP address. An IPv4 literal is used as-is. A hostname is resolved with `socket.gethostbyname`. If resolution fails, geolocation and Shodan sections record that no IP was found.

IP geolocation prefers IPInfo when `IPINFO_TOKEN` is set, and also queries ip-api.com. Findings include a `consolidated` object with city, region, country, coordinates, and ISP when those fields are present.

Shodan host lookup runs only when `SHODAN_API_KEY` is set. Without that key, findings record `available: false`.

Findings include `target`, `resolved_ip`, `geolocation`, and `shodan`.

This collector is on by default for domain inputs, together with the domain collector.

Tests use synthetic hosts and mocked lookups. They do not call live geolocation APIs.

## Inputs

A hostname, URL, or IPv4 address.

## Outputs

`target`, `resolved_ip`, `geolocation`, `shodan`.

## Sources

Local DNS resolution, IPInfo when `IPINFO_TOKEN` is set, ip-api.com, and Shodan when `SHODAN_API_KEY` is set.

## Limits

Resolution uses `socket.gethostbyname`. Shodan stays unavailable without a key.

## Failure behavior

If no IP can be resolved, geolocation and Shodan record that failure. Lookup errors stay inside their section.
