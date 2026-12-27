"""XiaoYi (小艺) inbound via the dual A2A WebSocket link."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import ssl
import time
from base64 import b64encode
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import (
    CONF_XIAOYI_AK,
    CONF_XIAOYI_AGENT_ID,
    CONF_XIAOYI_SK,
    CONF_XIAOYI_WS_URL_1,
    CONF_XIAOYI_WS_URL_2,
    XIAOYI_DEFAULT_WS_URL_1,
    XIAOYI_DEFAULT_WS_URL_2,
)
from . import InboundCallback
from .base import InboundClientBase

_LOGGER = logging.getLogger(__name__)


def _auth_headers(ak: str, sk: str, agent_id: str) -> dict[str, str]:
    ts = str(int(time.time() * 1000))
    digest = hmac.new(sk.encode(), ts.encode(), hashlib.sha256).digest()
    return {
        "x-access-key": ak,
        "x-sign": b64encode(digest).decode("ascii"),
        "x-ts": ts,
        "x-agent-id": agent_id,
    }


def _ssl_for(url: str) -> bool | ssl.SSLContext:
    parsed = urlparse(url)
    if parsed.scheme != "wss" or not parsed.hostname:
        return True
    host = parsed.hostname
    is_ip = (host.count(".") == 3 and all(p.isdigit() for p in host.split("."))) or ":" in host
    if not is_ip:
        return True
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _extract_text(message: dict[str, Any]) -> str:
    parts = (((message.get("params") or {}).get("message") or {}).get("parts") or [])
    chunks: list[str] = []
    for part in parts:
        if isinstance(part, dict) and part.get("kind") == "text":
            value = str(part.get("text") or "").strip()
            if value:
                chunks.append(value)
    return "\n".join(chunks).strip()


class XiaoYiClient(InboundClientBase):
    platform = "xiaoyi"

    def __init__(self, hass: HomeAssistant, config: dict, on_message: InboundCallback) -> None:
        super().__init__(hass, config, on_message)
        self._ak = str(config.get(CONF_XIAOYI_AK, "")).strip()
        self._sk = str(config.get(CONF_XIAOYI_SK, "")).strip()
        self._agent_id = str(config.get(CONF_XIAOYI_AGENT_ID, "")).strip()
        self._urls = [
            str(config.get(CONF_XIAOYI_WS_URL_1, "")).strip() or XIAOYI_DEFAULT_WS_URL_1,
            str(config.get(CONF_XIAOYI_WS_URL_2, "")).strip() or XIAOYI_DEFAULT_WS_URL_2,
        ]
        self._seen_task_ids: set[str] = set()

    async def async_listen(self, on_message: InboundCallback) -> None:
        session = async_get_clientsession(self.hass)
        tasks = [self._listen_server(session, url, on_message) for url in self._urls]
        self._status = "connected"
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()

    async def _listen_server(
        self, session: aiohttp.ClientSession, url: str, on_message: InboundCallback
    ) -> None:
        headers = _auth_headers(self._ak, self._sk, self._agent_id)
        async with session.ws_connect(
            url, headers=headers, ssl=_ssl_for(url), heartbeat=20
        ) as ws:
            await ws.send_json({"msgType": "clawd_bot_init", "agentId": self._agent_id})
            async for raw in ws:
                if raw.type != aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    message = json.loads(raw.data)
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                agent_id = str(message.get("agentId") or "")
                if agent_id and agent_id != self._agent_id:
                    continue
                if str(message.get("method") or "") != "message/stream":
                    continue
                task_id = str(message.get("id") or "")
                if task_id:
                    if task_id in self._seen_task_ids:
                        continue
                    self._seen_task_ids.add(task_id)
                    if len(self._seen_task_ids) > 1024:
                        self._seen_task_ids = set(list(self._seen_task_ids)[-512:])
                text = _extract_text(message)
                if text:
                    await self.async_emit(on_message, text)
