"""IP/location intelligence — IP geolocation, address lookup, nearby entities."""

import asyncio
import socket
from typing import Any

from ghost.core.config import Config
from ghost.modules.base import BaseCollector, CollectorResult


class GeolocationCollector(BaseCollector):
    """Geolocation and IP intelligence."""

    name = "geolocation"

    def __init__(self, config: Config):
        super().__init__(config)

    async def _gather(self, target: str, input_type: str = "domain") -> dict[str, Any]:
        """Run geolocation intelligence gathering."""
        # Resolve domain to IP if needed
        ip = await self._resolve_to_ip(target)

        results = await asyncio.gather(
            self._ip_geolocation(ip) if ip else asyncio.coroutine(lambda: {"error": "No IP"})(),
            self._shodan_lookup(ip) if ip else asyncio.coroutine(lambda: {"error": "No IP"})(),
            return_exceptions=True,
        )

        return {
            "target": target,
            "resolved_ip": ip,
            "geolocation": results[0] if not isinstance(results[0], Exception) else {"error": str(results[0])},
            "shodan": results[1] if not isinstance(results[1], Exception) else {"error": str(results[1])},
        }

    async def _resolve_to_ip(self, target: str) -> str | None:
        """Resolve a hostname/domain to IP address."""
        target = target.replace("http://", "").replace("https://", "").split("/")[0]

        # Check if already an IP
        try:
            socket.inet_aton(target)
            return target
        except socket.error:
            pass

        try:
            return socket.gethostbyname(target)
        except socket.gaierror:
            return None

    async def _ip_geolocation(self, ip: str) -> dict:
        """Get geolocation data for an IP address."""
        results = {}

        # IPInfo.io
        if self.config.has_api_key("ipinfo_token"):
            try:
                async with self.session() as session:
                    url = f"https://ipinfo.io/{ip}?token={self.config.ipinfo_token}"
                    async with session.get(url) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            results["ipinfo"] = {
                                "ip": data.get("ip"),
                                "city": data.get("city"),
                                "region": data.get("region"),
                                "country": data.get("country"),
                                "location": data.get("loc"),
                                "org": data.get("org"),
                                "postal": data.get("postal"),
                                "timezone": data.get("timezone"),
                                "hostname": data.get("hostname"),
                            }
            except Exception as e:
                results["ipinfo"] = {"error": str(e)}

        # Free fallback: ip-api.com
        try:
            async with self.session() as session:
                url = f"http://ip-api.com/json/{ip}?fields=status,message,continent,country,countryCode,region,regionName,city,zip,lat,lon,timezone,isp,org,as,asname,mobile,proxy,hosting,query"
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if data.get("status") == "success":
                            results["ip_api"] = {
                                "ip": data.get("query"),
                                "continent": data.get("continent"),
                                "country": data.get("country"),
                                "country_code": data.get("countryCode"),
                                "region": data.get("regionName"),
                                "city": data.get("city"),
                                "zip": data.get("zip"),
                                "latitude": data.get("lat"),
                                "longitude": data.get("lon"),
                                "timezone": data.get("timezone"),
                                "isp": data.get("isp"),
                                "org": data.get("org"),
                                "as": data.get("as"),
                                "as_name": data.get("asname"),
                                "is_mobile": data.get("mobile"),
                                "is_proxy": data.get("proxy"),
                                "is_hosting": data.get("hosting"),
                            }
        except Exception as e:
            results["ip_api"] = {"error": str(e)}

        # Consolidate best data
        best = results.get("ipinfo", results.get("ip_api", {}))
        results["consolidated"] = {
            "ip": ip,
            "city": best.get("city"),
            "region": best.get("region") or best.get("regionName"),
            "country": best.get("country"),
            "latitude": best.get("latitude")
            or (best.get("location", ",").split(",")[0] if best.get("location") else None),
            "longitude": best.get("longitude")
            or (best.get("location", ",").split(",")[1] if best.get("location") else None),
            "isp": best.get("isp") or best.get("org"),
        }

        return results

    async def _shodan_lookup(self, ip: str) -> dict:
        """Look up IP on Shodan for open ports and services."""
        if not self.config.has_api_key("shodan_api_key"):
            return {"available": False, "note": "Shodan API key not configured"}

        try:
            async with self.session() as session:
                url = f"https://api.shodan.io/shodan/host/{ip}?key={self.config.shodan_api_key}"
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return {
                            "available": True,
                            "ip": data.get("ip_str"),
                            "os": data.get("os"),
                            "ports": data.get("ports", []),
                            "hostnames": data.get("hostnames", []),
                            "org": data.get("org"),
                            "isp": data.get("isp"),
                            "vulns": data.get("vulns", []),
                            "last_update": data.get("last_update"),
                            "services": [
                                {
                                    "port": s.get("port"),
                                    "protocol": s.get("transport"),
                                    "product": s.get("product"),
                                    "version": s.get("version"),
                                    "banner": s.get("data", "")[:200],
                                }
                                for s in data.get("data", [])[:20]
                            ],
                        }
                    return {"available": True, "error": f"Status {resp.status}"}
        except Exception as e:
            return {"available": False, "error": str(e)}

    async def collect(self, target: str, input_type: str = "geolocation") -> CollectorResult:
        data = await self._gather(target, input_type)
        if isinstance(data, dict) and set(data) == {"error"}:
            return self.fail(str(data["error"]))
        return self.ok(data)
