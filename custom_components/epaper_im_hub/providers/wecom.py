"""WeCom (企业微信) inbound via the aibot WebSocket gateway."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import CONF_WECOM_BOT_ID, CONF_WECOM_SECRET, WECOM_WS_URL
from . import InboundCallback
from .base import InboundClientBase

_LOGGER = logging.getLogger(__name__)


def _extract_text(body: dict[str, Any]) -> str:
    parts: list[str] = []
    if body.get("msgtype") == "mixed":
        for item in (body.get("mixed") or {}).get("msg_item") or []:
            if isinstance(item, dict) and item.get("msgtype") == "text":
                value = str((item.get("text") or {}).get("content") or "").strip()
                if value:
                    parts.append(value)
    else:
        value = str((body.get("text") or {}).get("content") or "").strip()
        if value:
            parts.append(value)
        if body.get("msgtype") == "voice":
            value = str((body.get("voice") or {}).get("content") or "").strip()
            if value:
                parts.append(value)
    return "\n".join(parts).strip()


class WeComClient(InboundClientBase):
    platform = "wecom"

    def __init__(self, hass: HomeAssistant, config: dict, on_message: InboundCallback) -> None:
        super().__init__(hass, config, on_message)
        self._bot_id = str(config.get(CONF_WECOM_BOT_ID, "")).strip()
        self._secret = str(config.get(CONF_WECOM_SECRET, "")).strip()
        self._seen: set[str] = set()

    async def async_listen(self, on_message: InboundCallback) -> None:
        session = async_get_clientsession(self.hass)
        async with session.ws_connect(WECOM_WS_URL, heartbeat=60) as ws:
            req_id = uuid4().hex
            await ws.send_json({
                "cmd": "aibot_subscribe",
                "headers": {"req_id": req_id},
                "body": {"bot_id": self._bot_id, "secret": self._secret},
            })
            self._status = "connected"
            # Wait for subscribe ack
            async for raw in ws:
                if raw.type != __import__("aiohttp").WSMsgType.TEXT:
                    continue
                frame = json.loads(raw.data)
                if str(frame.get("headers", {}).get("req_id", "")) == req_id:
                    break
            _LOGGER.info("WeCom subscribed")

            async for raw in ws:
                if raw.type != __import__("aiohttp").WSMsgType.TEXT:
                    continue
                frame = json.loads(raw.data)
                cmd = frame.get("cmd")
                if cmd not in ("aibot_msg_callback", "aibot_event_callback"):
                    continue
                body = frame.get("body") or {}
                msgid = str(body.get("msgid") or "")
                if msgid:
                    if msgid in self._seen:
                        continue
                    self._seen.add(msgid)
                    if len(self._seen) > 1024:
                        self._seen = set(list(self._seen)[-512:])
                if cmd == "aibot_event_callback":
                    continue
                text = _extract_text(body)
                if not text:
                    continue
                sender = str((body.get("from") or {}).get("userid") or body.get("from_userid") or "")
                await self.async_emit(on_message, text, sender)
