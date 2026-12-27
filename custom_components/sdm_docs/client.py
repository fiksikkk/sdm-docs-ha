"""Отправка в сервис документации: HTTPS, токен в `Authorization`. Только наружу — сервис в HA не ходит."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=30)


@dataclass
class Sent:
    """Итог отправки: `status` — HTTP (0 — сеть), `retry_after` — с, при 429."""

    status: int
    retry_after: float | None = None
    body: Any = None

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


class DocsClient:
    def __init__(self, session: aiohttp.ClientSession, url: str, obj: str, token: str) -> None:
        self._session = session
        self._base = f"{url.rstrip('/')}/api/{obj}/ha"
        self._token = token

    async def post(self, path: str, payload: dict[str, Any]) -> Sent:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        try:
            async with self._session.post(
                f"{self._base}/{path}",
                data=body,
                headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
                timeout=TIMEOUT,
            ) as r:
                retry = r.headers.get("Retry-After")
                try:
                    data = await r.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    data = None
                return Sent(r.status, float(retry) if retry and retry.replace(".", "", 1).isdigit() else None, data)
        except (TimeoutError, aiohttp.ClientError) as e:
            # в журнал — без токена и тела
            _LOGGER.warning("sdm_docs: сервис не ответил на %s: %s", path, type(e).__name__)
            return Sent(0)

    def report(self, states: dict[str, str]) -> Any:
        return self.post("report", {"schema": 1, "states": states})

    def registry(self, dump: dict[str, Any]) -> Any:
        return self.post("registry", dump)
