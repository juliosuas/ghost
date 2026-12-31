"""Shared collector protocol and injectable I/O ports.

Collectors receive Config plus HTTP, DNS, filesystem, and subprocess ports.
They return finding dicts only. They do not open SQLite, write reports, or
read process globals.
"""

from __future__ import annotations

import asyncio
import json
import socket
import ssl
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ghost1.domain import Config

COLLECTOR_NAMES: tuple[str, ...] = (
    "username",
    "email",
    "phone",
    "domain",
    "image",
    "geolocation",
    "social",
    "darkweb",
)
EXPERIMENTAL_COLLECTORS = frozenset({"social", "darkweb"})


@dataclass(frozen=True)
class HttpResponse:
    """Minimal HTTP response used by collectors and test fakes."""

    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""

    def json(self) -> Any:
        if not self.body:
            return None
        return json.loads(self.body.decode("utf-8"))

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


@dataclass(frozen=True)
class SubprocessResult:
    returncode: int
    stdout: bytes
    stderr: bytes


@runtime_checkable
class HttpPort(Protocol):
    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        allow_redirects: bool = True,
    ) -> HttpResponse: ...

    async def head(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        allow_redirects: bool = True,
    ) -> HttpResponse: ...


@runtime_checkable
class DnsPort(Protocol):
    def resolve(self, name: str, rdtype: str) -> list[str]: ...

    def resolve_mx(self, name: str) -> list[tuple[int, str]]: ...

    def lookup_ipv4(self, host: str) -> str | None: ...


@runtime_checkable
class FilesystemPort(Protocol):
    def read_bytes(self, path: str) -> bytes | None: ...


@runtime_checkable
class SubprocessPort(Protocol):
    async def run(self, argv: Sequence[str], *, timeout: float) -> SubprocessResult: ...


@runtime_checkable
class WhoisPort(Protocol):
    def lookup(self, domain: str) -> dict[str, Any]: ...


@runtime_checkable
class TlsPort(Protocol):
    def peer_cert(self, host: str, port: int = 443, timeout: float = 10.0) -> dict[str, Any]: ...


@runtime_checkable
class GeocodePort(Protocol):
    def reverse(self, latitude: float, longitude: float) -> dict[str, Any] | None: ...


@runtime_checkable
class Collector(Protocol):
    name: str
    experimental: bool

    async def collect(self, target: str, input_type: str) -> dict[str, Any]: ...


@dataclass
class CollectorPorts:
    """Bundle of I/O ports injected into every collector."""

    http: HttpPort
    dns: DnsPort
    filesystem: FilesystemPort
    subprocess: SubprocessPort
    whois: WhoisPort
    tls: TlsPort
    geocode: GeocodePort


class AiohttpHttp:
    """Default HTTP adapter. Tests inject a fake instead of this class."""

    def __init__(self, timeout: int, user_agent: str) -> None:
        self._timeout = timeout
        self._user_agent = user_agent

    def _headers(self, headers: Mapping[str, str] | None) -> dict[str, str]:
        merged = {"User-Agent": self._user_agent}
        if headers:
            merged.update(headers)
        return merged

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        allow_redirects: bool = True,
    ) -> HttpResponse:
        return await self._request("GET", url, headers=headers, allow_redirects=allow_redirects)

    async def head(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        allow_redirects: bool = True,
    ) -> HttpResponse:
        return await self._request("HEAD", url, headers=headers, allow_redirects=allow_redirects)

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None,
        allow_redirects: bool,
    ) -> HttpResponse:
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=self._timeout)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            request = session.get if method == "GET" else session.head
            async with request(
                url,
                headers=self._headers(headers),
                allow_redirects=allow_redirects,
            ) as resp:
                body = b"" if method == "HEAD" else await resp.read()
                raw_headers = getattr(resp, "headers", {}) or {}
                return HttpResponse(status=resp.status, headers=dict(raw_headers), body=body)


class DnspythonDns:
    """Default DNS adapter using dnspython and the system resolver."""

    def resolve(self, name: str, rdtype: str) -> list[str]:
        import dns.resolver

        answers = dns.resolver.resolve(name, rdtype)
        return [str(record) for record in answers]

    def resolve_mx(self, name: str) -> list[tuple[int, str]]:
        import dns.resolver

        answers = dns.resolver.resolve(name, "MX")
        return [(int(record.preference), str(record.exchange).rstrip(".")) for record in answers]

    def lookup_ipv4(self, host: str) -> str | None:
        try:
            socket.inet_aton(host)
            return host
        except OSError:
            pass
        try:
            return socket.gethostbyname(host)
        except socket.gaierror:
            return None


class LocalFilesystem:
    def read_bytes(self, path: str) -> bytes | None:
        file_path = Path(path)
        if file_path.is_file():
            return file_path.read_bytes()
        return None


class AsyncSubprocess:
    async def run(self, argv: Sequence[str], *, timeout: float) -> SubprocessResult:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return SubprocessResult(returncode=proc.returncode or 0, stdout=stdout, stderr=stderr)


class OptionalWhois:
    """WHOIS lookup when the optional ``whois`` package imports."""

    def lookup(self, domain: str) -> dict[str, Any]:
        import whois

        record = whois.whois(domain)
        emails = record.emails
        if isinstance(emails, str):
            emails = [emails]
        name_servers = record.name_servers
        if isinstance(name_servers, str):
            name_servers = [name_servers]
        return {
            "registrar": record.registrar,
            "creation_date": record.creation_date,
            "expiration_date": record.expiration_date,
            "updated_date": getattr(record, "updated_date", None),
            "name_servers": list(name_servers) if name_servers else [],
            "org": record.org,
            "name": getattr(record, "name", None),
            "country": record.country,
            "state": getattr(record, "state", None),
            "emails": list(emails) if emails else [],
            "dnssec": getattr(record, "dnssec", None),
        }


class SocketTls:
    def peer_cert(self, host: str, port: int = 443, timeout: float = 10.0) -> dict[str, Any]:
        context = ssl.create_default_context()
        raw = socket.socket()
        try:
            raw.settimeout(timeout)
            with context.wrap_socket(raw, server_hostname=host) as conn:
                conn.connect((host, port))
                cert = conn.getpeercert()
        finally:
            raw.close()
        return cert or {}


class NominatimGeocode:
    def reverse(self, latitude: float, longitude: float) -> dict[str, Any] | None:
        from geopy.geocoders import Nominatim

        locator = Nominatim(user_agent="ghost-osint")
        location = locator.reverse(f"{latitude}, {longitude}")
        if location is None:
            return None
        raw = location.raw if isinstance(location.raw, dict) else {}
        address = raw.get("address", {}) if isinstance(raw, dict) else {}
        return {"address": location.address, "raw": address}


def default_ports(config: Config) -> CollectorPorts:
    """Build production adapters from Config timeouts and User-Agent."""
    return CollectorPorts(
        http=AiohttpHttp(config.request_timeout, config.user_agent),
        dns=DnspythonDns(),
        filesystem=LocalFilesystem(),
        subprocess=AsyncSubprocess(),
        whois=OptionalWhois(),
        tls=SocketTls(),
        geocode=NominatimGeocode(),
    )


def resolve_ports(config: Config, ports: CollectorPorts | None) -> CollectorPorts:
    return ports if ports is not None else default_ports(config)
