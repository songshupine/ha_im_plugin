"""QQ bot inbound via the official WebSocket gateway."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import (
    CONF_QQ_APP_ID,
    CONF_QQ_CLIENT_SECRET,
    QQ_API_BASE,
    QQ_INTENTS,
    QQ_TOKEN_URL,
)
from . import InboundCallback
from .base import InboundClientBase

_LOGGER = logging.getLogger(__name__)

_INBOUND_EVENTS = {
    "C2C_MESSAGE_CREATE",
    "GROUP_AT_MESSAGE_CREATE",
    "AT_MESSAGE_CREATE",
    "DIRECT_MESSAGE_CREATE",
}


def _face_tags_to_text(content: str) -> str:
    """Convert QQ face tags to a readable placeholder (mirrors upstream)."""
    import re

    return re.sub(r"<face:(\d+)>", lambda m: f"[表情{m.group(1)}]", content or "")


class QQClient(InboundClientBase):
    platform = "qq"

    def __init__(self, hass: HomeAssistant, config: dict, on_message: InboundCallback) -> None:
        super().__init__(hass, config, on_message)
        self._app_id = str(config.get(CONF_QQ_APP_ID, "")).strip()
        self._secret = str(config.get(CONF_QQ_CLIENT_SECRET, "")).strip()
        self._token = ""
        self._token_expire = 0.0
        self._seen: set[str] = set()

    async def _get_token(self, session: aiohttp.ClientSession) -> str:
        now = asyncio.get_running_loop().time()
        if self._token and now < self._token_expire - 300:
            return self._token
        async with session.post(
            QQ_TOKEN_URL,
            json={"appId": self._app_id, "clientSecret": self._secret},
            timeout=15,
        ) as resp:
            data = await resp.json(content_type=None)
        if resp.status >= 400:
            raise RuntimeError(f"QQ token fetch failed: {resp.status}")
        token = str(data.get("access_token") or "")
        if not token:
            raise RuntimeError("QQ access_token missing")
        self._token = token
        self._token_expire = now + int(data.get("expires_in") or 7200)
        return token

    async def async_listen(self, on_message: InboundCallback) -> None:
        session = async_get_clientsession(self.hass)
        token = await self._get_token(session)
        async with session.get(
            f"{QQ_API_BASE}/gateway",
            headers={"Authorization": f"QQBot {token}"},
            timeout=15,
        ) as resp:
            data = await resp.json(content_type=None)
        gateway = str(data.get("url") or "")
        if not gateway:
            raise RuntimeError("QQ gateway url missing")

        heartbeat_task: asyncio.Task | None = None
        async with session.ws_connect(gateway, heartbeat=30) as ws:
            self._status = "connected"

            async def heartbeat() -> None:
                while True:
                    await asyncio.sleep(30)
                    try:
                        await ws.send_json({"op": 1, "d": int(asyncio.get_running_loop().time())})
                    except Exception:
                        break

            async for raw in ws:
                if raw.type != aiohttp.WSMsgType.TEXT:
                    continue
                payload = json.loads(raw.data)
                op = payload.get("op")
                data = payload.get("d") or {}

                if op == 10:  # HELLO
                    interval = int(data.get("heartbeat_interval") or 30000) / 1000
                    if heartbeat_task:
                        heartbeat_task.cancel()
                    heartbeat_task = asyncio.create_task(heartbeat())
                    await ws.send_json({
                        "op": 2,
                        "d": {
                            "token": f"QQBot {token}",
                            "intents": QQ_INTENTS,
                            "shard": [0, 1],
                        },
                    })
                    continue

                if op == 9 or op == 7:  # invalid session / reconnect requested
                    break

                event_type = payload.get("t")
                if event_type not in _INBOUND_EVENTS:
                    continue
                msg_id = str(data.get("id") or "")
                if msg_id:
                    if msg_id in self._seen:
                        continue
                    self._seen.add(msg_id)
                    if len(self._seen) > 1024:
                        self._seen = set(list(self._seen)[-512:])

                content = _face_tags_to_text(str(data.get("content") or "")).strip()
                if not content:
                    continue
                author = data.get("author") or {}
                sender = str(author.get("username") or author.get("user_openid") or author.get("member_openid") or "")
                await self.async_emit(on_message, content, sender)

            if heartbeat_task:
                heartbeat_task.cancel()
