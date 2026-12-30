"""Experimental social probes: Instagram, X/Twitter, Reddit, TikTok, GitHub, LinkedIn."""

from __future__ import annotations

import asyncio
from typing import Any

from ghost1.collectors.protocol import CollectorPorts, resolve_ports
from ghost1.domain import Config

PLATFORM_ORDER = ("instagram", "twitter", "reddit", "tiktok", "github", "linkedin")
GHOST_UA = "Ghost-OSINT/1.0"


def normalize_username(target: str) -> str:
    if "@" in target:
        return target.split("@")[-1]
    return target.strip()


class SocialCollector:
    name = "social"
    experimental = True

    def __init__(self, config: Config, ports: CollectorPorts | None = None) -> None:
        self.config = config
        self.ports = resolve_ports(config, ports)

    async def collect(self, target: str, input_type: str = "username") -> dict[str, Any]:
        del input_type
        username = normalize_username(target)
        results = await asyncio.gather(
            self._instagram(username),
            self._twitter(username),
            self._reddit(username),
            self._tiktok(username),
            self._github(username),
            self._linkedin(username),
            return_exceptions=True,
        )
        platforms: dict[str, Any] = {}
        for name, result in zip(PLATFORM_ORDER, results):
            platforms[name] = {"error": str(result)} if isinstance(result, Exception) else result

        profiles = []
        for name, data in platforms.items():
            if isinstance(data, dict) and data.get("found"):
                profiles.append(
                    {
                        "platform": name,
                        "username": data.get("username", username),
                        "url": data.get("url", ""),
                        "display_name": data.get("display_name", ""),
                        "bio": data.get("bio", ""),
                        "followers": data.get("followers"),
                        "following": data.get("following"),
                        "posts": data.get("posts"),
                        "verified": data.get("verified", False),
                        "created_at": data.get("created_at"),
                    }
                )
        return {
            "username": username,
            "platforms": platforms,
            "profiles": profiles,
            "total_found": len(profiles),
        }

    async def _instagram(self, username: str) -> dict[str, Any]:
        url = f"https://www.instagram.com/{username}/"
        try:
            response = await self.ports.http.get(url, headers={"User-Agent": self.config.user_agent})
            if response.status == 200:
                return {"found": True, "url": url, "username": username, "platform": "Instagram"}
            return {"found": False}
        except Exception as exc:
            return {"found": False, "error": str(exc)}

    async def _twitter(self, username: str) -> dict[str, Any]:
        if self.config.has_api_key("twitter_bearer_token"):
            try:
                url = (
                    f"https://api.twitter.com/2/users/by/username/{username}"
                    "?user.fields=description,created_at,public_metrics,verified,location,profile_image_url"
                )
                headers = {"Authorization": f"Bearer {self.config.twitter_bearer_token}"}
                response = await self.ports.http.get(url, headers=headers)
                if response.status == 200:
                    payload = (response.json() or {}).get("data", {})
                    metrics = payload.get("public_metrics", {})
                    return {
                        "found": True,
                        "url": f"https://x.com/{username}",
                        "username": payload.get("username", username),
                        "display_name": payload.get("name"),
                        "bio": payload.get("description"),
                        "location": payload.get("location"),
                        "followers": metrics.get("followers_count"),
                        "following": metrics.get("following_count"),
                        "posts": metrics.get("tweet_count"),
                        "verified": payload.get("verified", False),
                        "created_at": payload.get("created_at"),
                        "profile_image": payload.get("profile_image_url"),
                        "platform": "Twitter/X",
                    }
            except Exception as exc:
                return {"found": False, "error": str(exc)}
        try:
            url = f"https://x.com/{username}"
            response = await self.ports.http.get(
                url,
                headers={"User-Agent": self.config.user_agent},
                allow_redirects=False,
            )
            return {
                "found": response.status == 200,
                "url": url,
                "username": username,
                "platform": "Twitter/X",
            }
        except Exception:
            return {"found": False}

    async def _reddit(self, username: str) -> dict[str, Any]:
        try:
            url = f"https://www.reddit.com/user/{username}/about.json"
            response = await self.ports.http.get(url, headers={"User-Agent": GHOST_UA})
            if response.status == 200:
                payload = (response.json() or {}).get("data", {})
                subreddit = payload.get("subreddit") or {}
                return {
                    "found": True,
                    "url": f"https://www.reddit.com/user/{username}",
                    "username": payload.get("name", username),
                    "display_name": subreddit.get("title", ""),
                    "bio": subreddit.get("public_description", ""),
                    "karma_post": payload.get("link_karma", 0),
                    "karma_comment": payload.get("comment_karma", 0),
                    "created_at": payload.get("created_utc"),
                    "verified": payload.get("verified", False),
                    "is_gold": payload.get("is_gold", False),
                    "platform": "Reddit",
                }
            return {"found": False}
        except Exception as exc:
            return {"found": False, "error": str(exc)}

    async def _tiktok(self, username: str) -> dict[str, Any]:
        url = f"https://www.tiktok.com/@{username}"
        try:
            response = await self.ports.http.get(url, headers={"User-Agent": self.config.user_agent})
            if response.status == 200:
                return {"found": True, "url": url, "username": username, "platform": "TikTok"}
            return {"found": False}
        except Exception as exc:
            return {"found": False, "error": str(exc)}

    async def _github(self, username: str) -> dict[str, Any]:
        try:
            url = f"https://api.github.com/users/{username}"
            headers = {"User-Agent": GHOST_UA, "Accept": "application/vnd.github.v3+json"}
            response = await self.ports.http.get(url, headers=headers)
            if response.status == 200:
                payload = response.json() or {}
                return {
                    "found": True,
                    "url": payload.get("html_url"),
                    "username": payload.get("login"),
                    "display_name": payload.get("name"),
                    "bio": payload.get("bio"),
                    "location": payload.get("location"),
                    "company": payload.get("company"),
                    "blog": payload.get("blog"),
                    "followers": payload.get("followers"),
                    "following": payload.get("following"),
                    "public_repos": payload.get("public_repos"),
                    "created_at": payload.get("created_at"),
                    "platform": "GitHub",
                }
            return {"found": False}
        except Exception as exc:
            return {"found": False, "error": str(exc)}

    async def _linkedin(self, username: str) -> dict[str, Any]:
        url = f"https://www.linkedin.com/in/{username}"
        try:
            response = await self.ports.http.get(
                url,
                headers={"User-Agent": self.config.user_agent},
                allow_redirects=False,
            )
            return {
                "found": response.status == 200,
                "url": url,
                "username": username,
                "platform": "LinkedIn",
            }
        except Exception:
            return {"found": False}
