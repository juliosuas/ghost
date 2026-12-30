# Domain collector

The domain collector inspects one hostname. It strips `http://` or `https://` and drops any path, then lowercases the remainder.

It gathers WHOIS when the `whois` package can answer, DNS records for A, AAAA, MX, NS, TXT, CNAME, SOA, and SRV, subdomain names from certificate transparency plus a short common-name list, HTTP headers and page signatures for a coarse tech stack, the TLS certificate on port 443, and Wayback Machine availability.

Findings include `domain`, `whois`, `dns`, `subdomains`, `tech_stack`, `ssl`, and `wayback`. A failed sub-check stores an `error` field on that section. The rest of the collector still returns.

This collector is on by default for domain inputs. Default domain routing also runs the geolocation collector.

Tests use synthetic hostnames such as `example.com`. They do not depend on live DNS or WHOIS answers.

## Inputs

One hostname or URL. Scheme and path are removed. The remainder is lowercased.

## Outputs

`domain`, `whois`, `dns`, `subdomains`, `tech_stack`, `ssl`, `wayback`.

## Sources

WHOIS, DNS, crt.sh certificate transparency, a short common subdomain list, the site's HTTP response, the TLS certificate on port 443, and the Wayback Machine.

## Limits

Subdomain enumeration is certificate transparency plus a fixed common-name list. It is not a full brute force.

## Failure behavior

A failed sub-check stores `error` on that section. The other sections still return.
