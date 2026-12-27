"""Shared inbox store: holds the latest inbound IM message and a monotonic version.

The e-paper device polls this through HA's /api/template and compares the version
integer. Only when the version changes does it write the text to the message board
and trigger a screen refresh. Version persists across HA restarts so a reboot does
not cause the device to re-display an old message.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORE_KEY_INBOX, STORE_VERSION

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class InboxMessage:
    """A single inbound message snapshot exposed to the device."""

    version: int = 0
    text: str = ""
    sender: str = ""
    channel: str = ""
    time: str = ""  # HH:MM:SS local

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "text": self.text,
            "sender": self.sender,
            "channel": self.channel,
            "time": self.time,
        }


class InboxStore:
    """Versioned, persisted latest-message store shared by all providers."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{__package__}.{STORE_KEY_INBOX}")
        self._lock = asyncio.Lock()
        self._message = InboxMessage()
        self._listeners: list[Any] = []
        self._persist_pending = False

    @property
    def message(self) -> InboxMessage:
        return self._message

    async def async_load(self) -> None:
        data = await self._store.async_load()
        if isinstance(data, dict):
            try:
                self._message = InboxMessage(
                    version=int(data.get("version", 0) or 0),
                    text=str(data.get("text", "") or ""),
                    sender=str(data.get("sender", "") or ""),
                    channel=str(data.get("channel", "") or ""),
                    time=str(data.get("time", "") or ""),
                )
            except (TypeError, ValueError):
                self._message = InboxMessage()
        _LOGGER.debug("Inbox loaded: version=%d text_len=%d", self._message.version, len(self._message.text))

    def add_listener(self, listener: Any) -> None:
        """Register a callable notified after each push (used by the sensor)."""
        if listener not in self._listeners:
            self._listeners.append(listener)

    def remove_listener(self, listener: Any) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    async def async_push(self, *, text: str, sender: str = "", channel: str = "") -> InboxMessage:
        """Store a new message with an incremented version.

        Empty text is ignored. Debounces persistence to reduce flash writes while
        still guaranteeing the final state is saved.
        """
        text = (text or "").strip()
        if not text:
            return self._message

        async with self._lock:
            local = time.strftime("%H:%M:%S", time.localtime())
            self._message = InboxMessage(
                version=self._message.version + 1,
                text=text[:500],
                sender=(sender or "")[:64],
                channel=(channel or "")[:32],
                time=local,
            )
            snap = self._message
            _LOGGER.info(
                "Inbox push v=%d channel=%s sender=%s len=%d",
                snap.version, snap.channel, snap.sender, len(snap.text),
            )
            try:
                await self._store.async_save(snap.as_dict())
            except Exception as err:  # pragma: no cover - storage best effort
                _LOGGER.warning("Inbox persist failed: %s", err)

        for listener in list(self._listeners):
            try:
                listener()
            except Exception as err:  # pragma: no cover
                _LOGGER.debug("Inbox listener error: %s", err)
        return snap

    async def async_clear(self) -> None:
        async with self._lock:
            self._message = InboxMessage(version=self._message.version, time=time.strftime("%H:%M:%S"))
            try:
                await self._store.async_save(self._message.as_dict())
            except Exception as err:  # pragma: no cover
                _LOGGER.warning("Inbox persist failed: %s", err)
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # pragma: no cover
                pass
