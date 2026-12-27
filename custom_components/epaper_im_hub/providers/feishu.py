"""Feishu (Lark) inbound via the official lark-oapi WebSocket long connection."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from homeassistant.core import HomeAssistant

from ..const import CONF_FEISHU_APP_ID, CONF_FEISHU_APP_SECRET
from . import InboundCallback
from .base import InboundClientBase

_LOGGER = logging.getLogger(__name__)


class FeishuClient(InboundClientBase):
    platform = "feishu"

    def __init__(self, hass: HomeAssistant, config: dict, on_message: InboundCallback) -> None:
        super().__init__(hass, config, on_message)
        self._app_id = str(config.get(CONF_FEISHU_APP_ID, "")).strip()
        self._app_secret = str(config.get(CONF_FEISHU_APP_SECRET, "")).strip()
        self._seen: set[str] = set()

    async def async_listen(self, on_message: InboundCallback) -> None:
        # Imported lazily so installations without Feishu configured do not need
        # the SDK import at module load time.
        import lark_oapi as lark

        loop = asyncio.get_running_loop()

        def on_event(data: object) -> None:
            event = getattr(data, "event", None)
            if not isinstance(event, dict):
                return
            message = event.get("message") or {}
            sender = event.get("sender") or {}
            msg_id = str(message.get("message_id") or "")
            if not msg_id or msg_id in self._seen:
                return
            self._seen.add(msg_id)
            if len(self._seen) > 1024:
                self._seen = set(list(self._seen)[-512:])

            text = ""
            try:
                content = json.loads(str(message.get("content") or ""))
                if isinstance(content, dict):
                    text = str(content.get("text") or "").strip()
            except (ValueError, TypeError):
                text = str(message.get("content") or "").strip()
            if not text:
                return
            sender_id = sender.get("sender_id") if isinstance(sender, dict) else None
            uid = ""
            if isinstance(sender_id, dict):
                uid = str(sender_id.get("open_id") or sender_id.get("user_id") or "")
            asyncio.run_coroutine_threadsafe(
                self.async_emit(on_message, text, uid), loop
            )

        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_customized_event("im.message.receive_v1", on_event)
            .build()
        )
        client = lark.ws.Client(
            self._app_id,
            self._app_secret,
            event_handler=handler,
            log_level=lark.LogLevel.WARN,
        )
        self._status = "connected"
        # The SDK's .start() is blocking; run it in an executor thread.
        await asyncio.to_thread(client.start)
