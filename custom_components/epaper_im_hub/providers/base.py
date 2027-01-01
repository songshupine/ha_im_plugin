"""Common reconnect/runner base for inbound-only IM clients."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from homeassistant.core import HomeAssistant

from . import InboundCallback

_LOGGER = logging.getLogger(__name__)


class InboundClientBase:
    """Runs a provider's listen loop with exponential-backoff reconnection.

    Subclasses implement ``async_listen(on_message)`` which must run until the
    connection drops (or is cancelled), forwarding text via ``on_message``.
    """

    platform = "base"

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict,
        on_message: InboundCallback,
    ) -> None:
        self.hass = hass
        self.config = config
        self.on_message = on_message
        self._task: asyncio.Task | None = None
        self._status = "disconnected"

    @property
    def status(self) -> str:
        return self._status

    def status_fn(self) -> str:
        return self._status

    async def async_start(self) -> None:
        if self._task is None:
            self._task = self.hass.async_create_background_task(
                self._runner(), f"epaper_im_hub_{self.platform}"
            )

    async def async_stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._status = "disconnected"

    async def _runner(self) -> None:
        attempt = 0
        while True:
            try:
                self._status = "connecting"
                await self.async_listen(self.on_message)
                attempt = 0
                self._status = "disconnected"
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - keep the channel alive
                attempt += 1
                self._status = "error"
                delay = min(5 * (2 ** min(attempt - 1, 6)), 300)
                _LOGGER.warning(
                    "%s listener error (attempt %d, retry in %ds): %s: %s",
                    self.platform, attempt, delay, type(err).__name__, err,
                )
                await asyncio.sleep(delay)
            else:
                await asyncio.sleep(2)
            finally:
                if self._status == "connecting":
                    self._status = "disconnected"

    async def async_listen(self, on_message: InboundCallback) -> None:
        raise NotImplementedError

    async def async_emit(self, on_message: InboundCallback, text: str, sender: str = "") -> None:
        """Normalize and forward a message, enforcing the device's 500-char cap."""
        text = (text or "").strip()
        if not text:
            return
        await on_message(text[:500], sender[:64] if sender else "", self.platform)
