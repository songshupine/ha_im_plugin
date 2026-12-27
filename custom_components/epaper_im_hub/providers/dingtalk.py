"""DingTalk inbound via the official Stream SDK (no webhook needed)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ..const import CONF_DINGTALK_CLIENT_ID, CONF_DINGTALK_CLIENT_SECRET
from . import InboundCallback
from .base import InboundClientBase

_LOGGER = logging.getLogger(__name__)


def _extract_text(data: dict[str, Any]) -> str:
    msgtype = str(data.get("msgtype") or "text").strip().lower()
    if msgtype == "text":
        return str(((data.get("text") or {}).get("content") or "")).strip()
    if msgtype == "audio":
        content = data.get("content") if isinstance(data.get("content"), dict) else {}
        return str(content.get("recognition") or (data.get("audio") or {}).get("recognition") or "").strip()
    return ""


class DingTalkClient(InboundClientBase):
    platform = "dingtalk"

    def __init__(self, hass: HomeAssistant, config: dict, on_message: InboundCallback) -> None:
        super().__init__(hass, config, on_message)
        self._client_id = str(config.get(CONF_DINGTALK_CLIENT_ID, "")).strip()
        self._secret = str(config.get(CONF_DINGTALK_CLIENT_SECRET, "")).strip()
        self._seen: set[str] = set()

    async def async_listen(self, on_message: InboundCallback) -> None:
        import dingtalk_stream

        loop = asyncio.get_running_loop()
        outer = self

        class _Handler(dingtalk_stream.ChatbotHandler):
            async def process(self, callback: Any) -> tuple[str, str]:
                raw = callback.data if isinstance(callback.data, dict) else {}
                msg_id = str(raw.get("msgId") or "").strip()
                if msg_id:
                    if msg_id in outer._seen:
                        return dingtalk_stream.AckMessage.STATUS_OK, "OK"
                    outer._seen.add(msg_id)
                    if len(outer._seen) > 1024:
                        outer._seen = set(list(outer._seen)[-512:])
                text = _extract_text(raw)
                if text:
                    sender = str(raw.get("senderNick") or raw.get("senderStaffId") or "")
                    asyncio.run_coroutine_threadsafe(
                        outer.async_emit(on_message, text, sender), loop
                    )
                return dingtalk_stream.AckMessage.STATUS_OK, "OK"

        credential = dingtalk_stream.Credential(self._client_id, self._secret)
        client = dingtalk_stream.DingTalkStreamClient(credential)
        client.register_callback_handler(dingtalk_stream.chatbot.ChatbotMessage.TOPIC, _Handler())
        self._status = "connected"
        await asyncio.to_thread(client.start_forever)
