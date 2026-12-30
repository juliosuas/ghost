"""In-memory collector ports. Tests never open the network."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from ghost1.collectors.protocol import CollectorPorts, HttpResponse, SubprocessResult


def json_response(payload: Any, status: int = 200, headers: Mapping[str, str] | None = None) -> HttpResponse:
    return HttpResponse(status=status, headers=dict(headers or {}), body=json.dumps(payload).encode("utf-8"))


def text_response(text: str, status: int = 200, headers: Mapping[str, str] | None = None) -> HttpResponse:
    return HttpResponse(status=status, headers=dict(headers or {}), body=text.encode("utf-8"))


def bytes_response(body: bytes, status: int = 200, headers: Mapping[str, str] | None = None) -> HttpResponse:
    return HttpResponse(status=status, headers=dict(headers or {}), body=body)


@dataclass
class FakeHttp:
    routes: dict[str, HttpResponse] = field(default_factory=dict)
    prefixes: list[tuple[str, HttpResponse]] = field(default_factory=list)
    default: HttpResponse = field(default_factory=lambda: HttpResponse(status=404, body=b""))
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    errors: dict[str, Exception] = field(default_factory=dict)

    def add(self, url: str, response: HttpResponse) -> None:
        self.routes[url] = response

    def add_prefix(self, prefix: str, response: HttpResponse) -> None:
        self.prefixes.append((prefix, response))

    def _lookup(self, url: str) -> HttpResponse:
        if url in self.errors:
            raise self.errors[url]
        if url in self.routes:
            return self.routes[url]
        for prefix, response in self.prefixes:
            if url.startswith(prefix):
                return response
        parsed = urlparse(url)
        stripped = parsed._replace(query="").geturl()
        if stripped in self.routes:
            return self.routes[stripped]
        return self.default

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        allow_redirects: bool = True,
    ) -> HttpResponse:
        self.calls.append(("GET", url, {"headers": dict(headers or {}), "allow_redirects": allow_redirects}))
        return self._lookup(url)

    async def head(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        allow_redirects: bool = True,
    ) -> HttpResponse:
        self.calls.append(("HEAD", url, {"headers": dict(headers or {}), "allow_redirects": allow_redirects}))
        return self._lookup(url)

    def urls(self, method: str | None = None) -> list[str]:
        if method is None:
            return [url for _, url, _ in self.calls]
        return [url for verb, url, _ in self.calls if verb == method]


@dataclass
class FakeDns:
    records: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    mx: dict[str, list[tuple[int, str]]] = field(default_factory=dict)
    ipv4: dict[str, str] = field(default_factory=dict)
    lookups: list[tuple[str, str]] = field(default_factory=list)

    def resolve(self, name: str, rdtype: str) -> list[str]:
        self.lookups.append((name, rdtype))
        key = (name, rdtype)
        if key not in self.records:
            raise LookupError(f"no {rdtype} for {name}")
        return list(self.records[key])

    def resolve_mx(self, name: str) -> list[tuple[int, str]]:
        self.lookups.append((name, "MX"))
        if name not in self.mx:
            raise LookupError(f"no MX for {name}")
        return list(self.mx[name])

    def lookup_ipv4(self, host: str) -> str | None:
        self.lookups.append((host, "A"))
        return self.ipv4.get(host)


@dataclass
class FakeFilesystem:
    files: dict[str, bytes] = field(default_factory=dict)

    def read_bytes(self, path: str) -> bytes | None:
        return self.files.get(path)


@dataclass
class FakeSubprocess:
    missing: bool = True
    stdout: bytes = b""
    stderr: bytes = b""
    error: Exception | None = None
    calls: list[tuple[tuple[str, ...], float]] = field(default_factory=list)

    async def run(self, argv: Sequence[str], *, timeout: float) -> SubprocessResult:
        self.calls.append((tuple(argv), timeout))
        if self.error is not None:
            raise self.error
        if self.missing:
            raise FileNotFoundError("sherlock")
        return SubprocessResult(returncode=0, stdout=self.stdout, stderr=self.stderr)


@dataclass
class FakeWhois:
    records: dict[str, dict[str, Any]] = field(default_factory=dict)
    error: Exception | None = None

    def lookup(self, domain: str) -> dict[str, Any]:
        if self.error is not None:
            raise self.error
        if domain not in self.records:
            raise RuntimeError("whois unavailable")
        return dict(self.records[domain])


@dataclass
class FakeTls:
    certs: dict[str, dict[str, Any]] = field(default_factory=dict)
    error: Exception | None = None

    def peer_cert(self, host: str, port: int = 443, timeout: float = 10.0) -> dict[str, Any]:
        del port, timeout
        if self.error is not None:
            raise self.error
        if host not in self.certs:
            raise OSError("tls failed")
        return dict(self.certs[host])


@dataclass
class FakeGeocode:
    places: dict[tuple[float, float], dict[str, Any]] = field(default_factory=dict)
    calls: list[tuple[float, float]] = field(default_factory=list)

    def reverse(self, latitude: float, longitude: float) -> dict[str, Any] | None:
        self.calls.append((latitude, longitude))
        return self.places.get((latitude, longitude))


def make_ports(
    *,
    http: FakeHttp | None = None,
    dns: FakeDns | None = None,
    filesystem: FakeFilesystem | None = None,
    subprocess: FakeSubprocess | None = None,
    whois: FakeWhois | None = None,
    tls: FakeTls | None = None,
    geocode: FakeGeocode | None = None,
) -> CollectorPorts:
    return CollectorPorts(
        http=http or FakeHttp(),
        dns=dns or FakeDns(),
        filesystem=filesystem or FakeFilesystem(),
        subprocess=subprocess or FakeSubprocess(),
        whois=whois or FakeWhois(),
        tls=tls or FakeTls(),
        geocode=geocode or FakeGeocode(),
    )
