"""Keep investigate off the live network during parity runs.

Loaded only when this directory is prepended to PYTHONPATH for a Ghost
subprocess. Replaces aiohttp's session with a local 404 stub so username
checks complete without contacting real sites.
"""

from __future__ import annotations

import aiohttp


class _OfflineResponse:
    status = 404
    headers = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self, *args, **kwargs):
        return {}

    async def read(self):
        return b""

    async def text(self):
        return ""


class _OfflineSession:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def get(self, *args, **kwargs):
        return _OfflineResponse()

    def post(self, *args, **kwargs):
        return _OfflineResponse()

    def request(self, *args, **kwargs):
        return _OfflineResponse()

    async def close(self):
        return None


aiohttp.ClientSession = _OfflineSession
