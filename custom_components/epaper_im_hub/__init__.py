"""The 墨水屏消息桥 integration.

Aggregates inbound messages from multiple IM platforms into a single versioned
inbox that the ESP32 e-paper device polls over HA's /api/template endpoint.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from . import const as C
from .inbox import InboxStore
from .models import HubRuntime
from .providers import async_start_provider

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    inbox = InboxStore(hass)
    await inbox.async_load()
    runtime = HubRuntime(inbox=inbox)
    hass.data.setdefault(C.DOMAIN, {})[entry.entry_id] = runtime

    channels: list[dict[str, Any]] = entry.options.get(C.CONF_CHANNELS, [])
    for channel in channels:
        if not channel.get(C.CONF_ENABLED, True):
            continue
        platform = channel.get(C.CONF_PLATFORM, "")
        try:
            # Providers emit positionally as (text, sender, channel);
            # async_push only accepts keywords — adapt between the two.
            async def _on_message(text: str, sender: str, chan: str) -> None:
                await inbox.async_push(text=text, sender=sender, channel=chan)

            client = await async_start_provider(hass, platform, channel, _on_message)
            runtime.clients[platform] = client
            _LOGGER.info("Started IM channel: %s", C.PROVIDER_NAMES.get(platform, platform))
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("Failed to start IM channel %s: %s", platform, err)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Manual push service: useful for testing and automation-driven messages.
    if not hass.services.has_service(C.DOMAIN, C.SERVICE_PUSH_MESSAGE):
        async def _push(call: ServiceCall) -> None:
            await inbox.async_push(
                text=str(call.data.get(C.ATTR_MESSAGE, "")),
                sender=str(call.data.get("sender", "")),
                channel=str(call.data.get("channel", "automation")),
            )

        hass.services.async_register(
            C.DOMAIN,
            C.SERVICE_PUSH_MESSAGE,
            _push,
            schema=vol.Schema({
                vol.Required(C.ATTR_MESSAGE): cv.string,
                vol.Optional("sender", default=""): cv.string,
                vol.Optional("channel", default="automation"): cv.string,
            }),
        )

    # Clear service keeps the version counter (device will show an empty board).
    if not hass.services.has_service(C.DOMAIN, "clear_inbox"):
        async def _clear(_: ServiceCall) -> None:
            await inbox.async_clear()

        hass.services.async_register(C.DOMAIN, "clear_inbox", _clear)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    runtime: HubRuntime | None = hass.data.get(C.DOMAIN, {}).pop(entry.entry_id, None)
    if runtime:
        for client in runtime.clients.values():
            try:
                await client.async_stop()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Error stopping client: %s", err)
    return unload_ok
