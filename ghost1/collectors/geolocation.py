"""Host-to-IPv4 resolution with ipinfo, ip-api, and optional Shodan."""

from __future__ import annotations

import asyncio
from typing import Any

from ghost1.collectors.protocol import CollectorPorts, resolve_ports
from ghost1.domain import Config

IP_API_FIELDS = (
    "status,message,continent,country,countryCode,region,regionName,city,zip,"
    "lat,lon,timezone,isp,org,as,asname,mobile,proxy,hosting,query"
)
SHODAN_SERVICE_CAP = 20
SHODAN_BANNER_CAP = 200


def normalize_host(target: str) -> str:
    return target.replace("http://", "").replace("https://", "").split("/")[0]


def _section(result: Any) -> dict[str, Any]:
    if isinstance(result, Exception):
        return {"error": str(result)}
    return result


class GeolocationCollector:
    name = "geolocation"
    experimental = False

    def __init__(self, config: Config, ports: CollectorPorts | None = None) -> None:
        self.config = config
        self.ports = resolve_ports(config, ports)

    async def collect(self, target: str, input_type: str = "domain") -> dict[str, Any]:
        del input_type
        ip = self.ports.dns.lookup_ipv4(normalize_host(target))
        if ip:
            geo_task = self._geolocate(ip)
            shodan_task = self._shodan(ip)
        else:
            geo_task = _immediate({"error": "No IP"})
            shodan_task = _immediate({"error": "No IP"})
        geo, shodan = await asyncio.gather(geo_task, shodan_task, return_exceptions=True)
        return {
            "target": target,
            "resolved_ip": ip,
            "geolocation": _section(geo),
            "shodan": _section(shodan),
        }

    async def _geolocate(self, ip: str) -> dict[str, Any]:
        results: dict[str, Any] = {}
        if self.config.has_api_key("ipinfo_token"):
            try:
                url = f"https://ipinfo.io/{ip}?token={self.config.ipinfo_token}"
                response = await self.ports.http.get(url)
                if response.status == 200:
                    payload = response.json() or {}
                    results["ipinfo"] = {
                        "ip": payload.get("ip"),
                        "city": payload.get("city"),
                        "region": payload.get("region"),
                        "country": payload.get("country"),
                        "location": payload.get("loc"),
                        "org": payload.get("org"),
                        "postal": payload.get("postal"),
                        "timezone": payload.get("timezone"),
                        "hostname": payload.get("hostname"),
                    }
            except Exception as exc:
                results["ipinfo"] = {"error": str(exc)}
        try:
            url = f"http://ip-api.com/json/{ip}?fields={IP_API_FIELDS}"
            response = await self.ports.http.get(url)
            if response.status == 200:
                payload = response.json() or {}
                if payload.get("status") == "success":
                    results["ip_api"] = {
                        "ip": payload.get("query"),
                        "continent": payload.get("continent"),
                        "country": payload.get("country"),
                        "country_code": payload.get("countryCode"),
                        "region": payload.get("regionName"),
                        "city": payload.get("city"),
                        "zip": payload.get("zip"),
                        "latitude": payload.get("lat"),
                        "longitude": payload.get("lon"),
                        "timezone": payload.get("timezone"),
                        "isp": payload.get("isp"),
                        "org": payload.get("org"),
                        "as": payload.get("as"),
                        "as_name": payload.get("asname"),
                        "is_mobile": payload.get("mobile"),
                        "is_proxy": payload.get("proxy"),
                        "is_hosting": payload.get("hosting"),
                    }
        except Exception as exc:
            results["ip_api"] = {"error": str(exc)}

        best = results.get("ipinfo", results.get("ip_api", {}))
        location = best.get("location") or ""
        lat_from_loc = location.split(",")[0] if location else None
        lon_from_loc = location.split(",")[1] if location and "," in location else None
        results["consolidated"] = {
            "ip": ip,
            "city": best.get("city"),
            "region": best.get("region") or best.get("regionName"),
            "country": best.get("country"),
            "latitude": best.get("latitude") or lat_from_loc,
            "longitude": best.get("longitude") or lon_from_loc,
            "isp": best.get("isp") or best.get("org"),
        }
        return results

    async def _shodan(self, ip: str) -> dict[str, Any]:
        if not self.config.has_api_key("shodan_api_key"):
            return {"available": False, "note": "Shodan API key not configured"}
        try:
            url = f"https://api.shodan.io/shodan/host/{ip}?key={self.config.shodan_api_key}"
            response = await self.ports.http.get(url)
            if response.status == 200:
                payload = response.json() or {}
                services = []
                for item in payload.get("data", [])[:SHODAN_SERVICE_CAP]:
                    banner = item.get("data", "") or ""
                    services.append(
                        {
                            "port": item.get("port"),
                            "protocol": item.get("transport"),
                            "product": item.get("product"),
                            "version": item.get("version"),
                            "banner": banner[:SHODAN_BANNER_CAP],
                        }
                    )
                return {
                    "available": True,
                    "ip": payload.get("ip_str"),
                    "os": payload.get("os"),
                    "ports": payload.get("ports", []),
                    "hostnames": payload.get("hostnames", []),
                    "org": payload.get("org"),
                    "isp": payload.get("isp"),
                    "vulns": payload.get("vulns", []),
                    "last_update": payload.get("last_update"),
                    "services": services,
                }
            return {"available": True, "error": f"Status {response.status}"}
        except Exception as exc:
            return {"available": False, "error": str(exc)}


async def _immediate(value: dict[str, Any]) -> dict[str, Any]:
    return value
