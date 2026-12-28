"""Notify: leave a note on TelltaleDNS's own charts."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MAX_NOTE
from .coordinator import TelltaleConfigEntry, TelltaleCoordinator
from .entity import TelltaleEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TelltaleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the notify entity."""
    async_add_entities([TelltaleChartNote(entry.runtime_data)])


class TelltaleChartNote(TelltaleEntity, NotifyEntity):
    """Marks this moment on every time chart, with a short text."""

    def __init__(self, coordinator: TelltaleCoordinator) -> None:
        """Set up the entity."""
        super().__init__(coordinator, "chart_note")

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Leave the note. TelltaleDNS takes one line of at most 200 characters."""
        text = " ".join(message.split())
        if len(text) > MAX_NOTE:
            text = f"{text[: MAX_NOTE - 1]}…"
        await self.coordinator.async_change(self.coordinator.client.add_note(text))
