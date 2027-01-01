"""Personal WeChat inbound via the ilink bot getupdates long-poll protocol.

This is the same protocol the firmware's wechat_bot.c used to poll directly from
the device; moving it here removes the per-minute TLS long-poll from the ESP32.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import CONF_WECHAT_ACCOUNT_ID, CONF_WECHAT_BASE_URL, CONF_WECHAT_TOKEN, WECHAT_DEFAULT_BASE_URL
from . import InboundCallback
from .base import InboundClientBase

_LOGGER = logging.getLogger(__name__)


def _random_uin() -> str:
    digest = hashlib.sha256(uuid4().bytes).digest()[:4]
    value = int.from_bytes(digest, "big", signed=False)
    return base64.b64encode(str(value).encode()).decode("ascii")


def _headers(body: str, token: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "AuthorizationType": "ilink_bot_token",
        "Content-Length": str(len(body.encode("utf-8"))),
        "X-WECHAT-UIN": _random_uin(),
        "iLink-App-Id": "bot",
        "iLink-App-ClientVersion": "1",
        "Authorization": f"Bearer {token}",
    }


def _extract_text(message: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in message.get("item_list") or []:
        if not isinstance(item, dict):
            continue
        text_item = item.get("text_item") or {}
        value = str(text_item.get("text") or "").strip()
        if value:
            parts.append(value)
    return "\n".join(parts).strip()


class WeChatClient(InboundClientBase):
    platform = "wechat"

    def __init__(self, hass: HomeAssistant, config: dict, on_message: InboundCallback) -> None:
        super().__init__(hass, config, on_message)
        self._token = str(config.get(CONF_WECHAT_TOKEN, "")).strip()
        self._base = str(config.get(CONF_WECHAT_BASE_URL, "")).strip() or WECHAT_DEFAULT_BASE_URL
        self._account = str(config.get(CONF_WECHAT_ACCOUNT_ID, "")).strip()
        self._buf = ""

    async def async_listen(self, on_message: InboundCallback) -> None:
        session = async_get_clientsession(self.hass)
        url = f"{self._base.rstrip('/')}/ilink/bot/getupdates"
        timeout = 50
        logged_connected = False
        consecutive_timeouts = 0
        while True:
            payload = {
                "get_updates_buf": self._buf,
                "base_info": {"channel_version": "epaper-im-hub"},
            }
            body = json.dumps(payload, ensure_ascii=False)
            try:
                async with session.post(
                    url, data=body.encode("utf-8"), headers=_headers(body, self._token),
                    timeout=timeout,
                ) as resp:
                    raw = await resp.text()
                    if resp.status >= 400:
                        raise RuntimeError(f"getupdates {resp.status}: {raw[:200]}")
            except (asyncio.TimeoutError, TimeoutError):
                # Long-poll window elapsed with no data — a normal condition
                # for getupdates, NOT an error: retry promptly and never let
                # it trigger the runner's exponential backoff.
                consecutive_timeouts += 1
                if consecutive_timeouts >= 3:
                    _LOGGER.warning(
                        "wechat getupdates timed out %d times in a row "
                        "(base=%s, local timeout=%.0fs) — server may be "
                        "unreachable or slow; keep polling",
                        consecutive_timeouts, self._base, timeout,
                    )
                    consecutive_timeouts = 0
                await asyncio.sleep(2)
                continue
            data = json.loads(raw) if raw else {}
            if not isinstance(data, dict):
                raise ValueError("invalid getupdates response")

            # errcode and ret both carry API errors (mirrors reference impl).
            errcode = data.get("errcode")
            ret = data.get("ret", 0)
            code = next(
                (v for v in (errcode, ret) if isinstance(v, int) and v != 0), 0
            )
            if code != 0:
                _LOGGER.warning(
                    "wechat getupdates error code=%s errmsg=%s (account=%s)",
                    code, data.get("errmsg") or data.get("error_msg") or "",
                    self._account or "?",
                )
                if code == -14:
                    _LOGGER.error(
                        "wechat session expired (errcode=-14): the bot token was "
                        "revoked or logged in elsewhere — re-scan the QR code to "
                        "rebind this channel"
                    )
                await asyncio.sleep(10)
                continue

            if not logged_connected:
                _LOGGER.info(
                    "wechat long-poll connected (account=%s base=%s)",
                    self._account or "?", self._base,
                )
                logged_connected = True

            new_buf = str(data.get("get_updates_buf") or "")
            if new_buf:
                self._buf = new_buf
            # Server window is in milliseconds; fall back to 50 s directly
            # when the field is absent (do NOT re-divide the fallback).
            lp_ms = int(data.get("longpolling_timeout_ms", 0) or 0)
            timeout = min(lp_ms / 1000 + 10, 65) if lp_ms > 0 else 50

            msgs = [m for m in (data.get("msgs") or []) if isinstance(m, dict)]
            for msg in msgs:
                sender = str(msg.get("from_user_id") or "")
                text = _extract_text(msg)
                _LOGGER.info(
                    "wechat inbound: from=%s text_len=%d", sender, len(text)
                )
                if text:
                    await self.async_emit(on_message, text, sender or self._account)
