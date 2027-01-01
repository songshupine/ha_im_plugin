"""Inbox sensor: state is the monotonic version, attributes carry the message.

The e-paper device reads this through HA's /api/template endpoint:

    {{ states('sensor.epaper_im_inbox') }}
    {{ state_attr('sensor.epaper_im_inbox','text') }}

A change in state (version) tells the device to refresh the message board.
"""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ATTR_CHANNEL, ATTR_SENDER, ATTR_TEXT, ATTR_TIME, DOMAIN
from .inbox import InboxStore
from .models import HubRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime: HubRuntime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            InboxSensor(runtime.inbox, entry),
            ChannelStatusSensor(runtime, entry),
        ],
        True,
    )


class InboxSensor(SensorEntity):
    """Latest inbound message; state = version integer.

    NOTE: the name must be ASCII. HA derives the entity_id from the entity
    name and strips CJK characters during slugification — a Chinese name
    would produce a random-suffix entity_id. Keeping "epaper_im_inbox" gives
    the deterministic id sensor.epaper_im_inbox that the e-paper firmware
    and docs reference.
    """

    _attr_has_entity_name = True
    _attr_name = "epaper_im_inbox"
    _attr_icon = "mdi:message-text"
    _attr_should_poll = False

    def __init__(self, inbox: InboxStore, entry: ConfigEntry) -> None:
        self._inbox = inbox
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_inbox"
        self._attr_native_value = inbox.message.version
        self._attrs: dict[str, str] = {
            ATTR_TEXT: inbox.message.text,
            ATTR_SENDER: inbox.message.sender,
            ATTR_CHANNEL: inbox.message.channel,
            ATTR_TIME: inbox.message.time,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._inbox.add_listener(self._handle_push)

    async def async_will_remove_from_hass(self) -> None:
        self._inbox.remove_listener(self._handle_push)
        await super().async_will_remove_from_hass()

    @callback
    def _handle_push(self) -> None:
        msg = self._inbox.message
        self._attr_native_value = msg.version
        self._attrs = {
            ATTR_TEXT: msg.text,
            ATTR_SENDER: msg.sender,
            ATTR_CHANNEL: msg.channel,
            ATTR_TIME: msg.time,
        }
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return self._attr_native_value

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return self._attrs


class ChannelStatusSensor(SensorEntity):
    """Diagnostic sensor summarising provider connection states.

    ASCII name for a deterministic entity_id (see InboxSensor note).
    """

    _attr_has_entity_name = True
    _attr_name = "epaper_im_channels"
    _attr_icon = "mdi:lan-connect"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(self, runtime: HubRuntime, entry: ConfigEntry) -> None:
        self._runtime = runtime
        self._attr_unique_id = f"{entry.entry_id}_channels"

    @property
    def native_value(self) -> str:
        clients = self._runtime.clients
        if not clients:
            return "no channels"
        online = sum(1 for c in clients.values() if c.status == "connected")
        return f"{online}/{len(clients)}"

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        statuses: dict[str, str] = {}
        for key, client in self._runtime.clients.items():
            statuses[key] = client.status
        return {"channels": statuses, "count": len(statuses)}
