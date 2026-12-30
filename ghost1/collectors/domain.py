"""Domain WHOIS, DNS, certificate-transparency subdomains, homepage tech, TLS, Wayback."""

from __future__ import annotations

import asyncio
from typing import Any

from ghost1.collectors.protocol import CollectorPorts, resolve_ports
from ghost1.domain import Config

DNS_TYPES = ("A", "AAAA", "MX", "NS", "TXT", "CNAME", "SOA", "SRV")
COMMON_SUBDOMAIN_LABELS = (
    "www",
    "mail",
    "ftp",
    "admin",
    "api",
    "dev",
    "staging",
    "test",
    "blog",
    "shop",
    "store",
    "app",
    "portal",
    "secure",
    "vpn",
    "remote",
    "webmail",
    "ns1",
    "ns2",
    "cdn",
    "media",
    "static",
    "docs",
    "help",
    "support",
    "status",
    "m",
    "mobile",
)
TECH_HEADER_NAMES = (
    "server",
    "x-powered-by",
    "x-generator",
    "x-aspnet-version",
    "x-frame-options",
    "content-security-policy",
    "strict-transport-security",
)
CMS_SIGNATURES = {
    "WordPress": ("wp-content", "wp-includes", "wordpress"),
    "Drupal": ("drupal", "sites/default"),
    "Joomla": ("joomla", "/administrator"),
    "Shopify": ("shopify", "cdn.shopify.com"),
    "Wix": ("wix.com", "wixstatic"),
    "Squarespace": ("squarespace",),
    "Ghost": ("ghost.org", "ghost-"),
    "Hugo": ("hugo", "gohugo"),
    "Next.js": ("__next", "_next"),
    "Nuxt": ("__nuxt", "_nuxt"),
}
CDN_SIGNATURES = {
    "cloudflare": "Cloudflare",
    "akamai": "Akamai",
    "fastly": "Fastly",
    "cloudfront": "CloudFront",
    "stackpath": "StackPath",
}
ANALYTICS_SIGNATURES = {
    "Google Analytics": ("google-analytics.com", "gtag", "ga("),
    "Google Tag Manager": ("googletagmanager.com",),
    "Facebook Pixel": ("facebook.com/tr", "fbq("),
    "Hotjar": ("hotjar.com",),
    "Mixpanel": ("mixpanel.com",),
    "Segment": ("segment.com/analytics",),
}


def normalize_domain(target: str) -> str:
    value = target.strip().lower()
    return value.replace("http://", "").replace("https://", "").split("/")[0]


def _section(result: Any) -> dict[str, Any]:
    if isinstance(result, Exception):
        return {"error": str(result)}
    return result


class DomainCollector:
    name = "domain"
    experimental = False

    def __init__(self, config: Config, ports: CollectorPorts | None = None) -> None:
        self.config = config
        self.ports = resolve_ports(config, ports)

    async def collect(self, target: str, input_type: str = "domain") -> dict[str, Any]:
        del input_type
        domain = normalize_domain(target)
        results = await asyncio.gather(
            self._whois(domain),
            self._dns(domain),
            self._subdomains(domain),
            self._tech(domain),
            self._ssl(domain),
            self._wayback(domain),
            return_exceptions=True,
        )
        keys = ("whois", "dns", "subdomains", "tech_stack", "ssl", "wayback")
        data = {key: _section(result) for key, result in zip(keys, results)}
        data["domain"] = domain
        return data

    async def _whois(self, domain: str) -> dict[str, Any]:
        try:
            record = self.ports.whois.lookup(domain)
            return {
                "registrar": record.get("registrar"),
                "creation_date": str(record["creation_date"]) if record.get("creation_date") else None,
                "expiration_date": str(record["expiration_date"]) if record.get("expiration_date") else None,
                "updated_date": str(record["updated_date"]) if record.get("updated_date") else None,
                "name_servers": list(record.get("name_servers") or []),
                "registrant": record.get("org") or record.get("name"),
                "country": record.get("country"),
                "state": record.get("state"),
                "emails": list(record.get("emails") or []),
                "dnssec": record.get("dnssec"),
            }
        except Exception as exc:
            return {"error": str(exc)}

    async def _dns(self, domain: str) -> dict[str, Any]:
        records: dict[str, list[str]] = {}
        for rdtype in DNS_TYPES:
            try:
                records[rdtype] = self.ports.dns.resolve(domain, rdtype)
            except Exception:
                pass
        return records

    async def _subdomains(self, domain: str) -> dict[str, Any]:
        found: set[str] = set()
        try:
            url = f"https://crt.sh/?q=%.{domain}&output=json"
            response = await self.ports.http.get(url)
            if response.status == 200:
                payload = response.json() or []
                for entry in payload:
                    for raw in str(entry.get("name_value", "")).split("\n"):
                        name = raw.strip().lower()
                        if name.endswith(domain) and "*" not in name:
                            found.add(name)
        except Exception:
            pass
        for label in COMMON_SUBDOMAIN_LABELS:
            host = f"{label}.{domain}"
            try:
                self.ports.dns.resolve(host, "A")
                found.add(host)
            except Exception:
                pass
        names = sorted(found)
        return {"subdomains": names, "count": len(names)}

    async def _tech(self, domain: str) -> dict[str, Any]:
        tech: dict[str, Any] = {
            "server": None,
            "framework": [],
            "cms": None,
            "cdn": None,
            "analytics": [],
            "headers": {},
        }
        try:
            response = await self.ports.http.get(
                f"https://{domain}",
                headers={"User-Agent": self.config.user_agent},
                allow_redirects=True,
            )
            headers = dict(response.headers)
            tech["headers"] = {key: value for key, value in headers.items() if key.lower() in TECH_HEADER_NAMES}
            tech["server"] = headers.get("Server") or headers.get("server")
            powered = headers.get("X-Powered-By") or headers.get("x-powered-by") or ""
            if powered:
                tech["framework"].append(powered)
            text = response.text()
            lowered = text.lower()
            for cms, signatures in CMS_SIGNATURES.items():
                if any(sig in lowered for sig in signatures):
                    tech["cms"] = cms
                    break
            header_blob = str(headers).lower()
            for signature, name in CDN_SIGNATURES.items():
                if signature in header_blob or signature in lowered:
                    tech["cdn"] = name
                    break
            for name, signatures in ANALYTICS_SIGNATURES.items():
                if any(sig in lowered for sig in signatures):
                    tech["analytics"].append(name)
        except Exception as exc:
            tech["error"] = str(exc)
        return tech

    async def _ssl(self, domain: str) -> dict[str, Any]:
        try:
            cert = self.ports.tls.peer_cert(domain, 443, 10.0)
            subject = dict(item[0] for item in cert.get("subject", ()))
            issuer = dict(item[0] for item in cert.get("issuer", ()))
            san = [entry[1] for entry in cert.get("subjectAltName", ())]
            return {
                "subject": subject,
                "issuer": issuer,
                "version": cert.get("version"),
                "serial_number": cert.get("serialNumber"),
                "not_before": cert.get("notBefore"),
                "not_after": cert.get("notAfter"),
                "san": san,
                "ocsp": cert.get("OCSP", []),
            }
        except Exception as exc:
            return {"error": str(exc)}

    async def _wayback(self, domain: str) -> dict[str, Any]:
        snapshot: dict[str, Any] = {}
        first_capture = None
        try:
            available = await self.ports.http.get(f"https://archive.org/wayback/available?url={domain}")
            if available.status == 200:
                payload = available.json() or {}
                snapshot = payload.get("archived_snapshots", {}).get("closest", {}) or {}
            cdx = await self.ports.http.get(
                f"https://web.archive.org/cdx/search/cdx?url={domain}&output=json&limit=1&fl=timestamp"
            )
            if cdx.status == 200:
                rows = cdx.json() or []
                if len(rows) > 1:
                    first_capture = rows[1][0]
            return {
                "available": bool(snapshot),
                "latest_snapshot": snapshot.get("url"),
                "latest_timestamp": snapshot.get("timestamp"),
                "first_capture": first_capture,
            }
        except Exception as exc:
            return {"error": str(exc)}
