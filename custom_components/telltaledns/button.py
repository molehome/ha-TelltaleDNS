"""Buttons: refresh the filter lists, acknowledge anomalies, flush the cache."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import TelltaleError
from .coordinator import TelltaleConfigEntry, TelltaleCoordinator
from .entity import TelltaleEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TelltaleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data
    async_add_entities([TelltaleFlushCache(coordinator)])
    if coordinator.data.lists is not None:
        async_add_entities([TelltaleRefreshLists(coordinator)])
    if coordinator.data.anomalies is not None:
        async_add_entities([TelltaleAcknowledge(coordinator)])


class TelltaleAcknowledge(TelltaleEntity, ButtonEntity):
    """Marks every waiting anomaly as seen."""

    def __init__(self, coordinator: TelltaleCoordinator) -> None:
        """Set up the button."""
        super().__init__(coordinator, "acknowledge_anomalies")

    async def async_press(self) -> None:
        """Acknowledge them."""
        await self.coordinator.async_acknowledge()


class TelltaleFlushCache(TelltaleEntity, ButtonEntity):
    """Forgets every cached answer, on every node."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: TelltaleCoordinator) -> None:
        """Set up the button."""
        super().__init__(coordinator, "flush_cache")

    async def async_press(self) -> None:
        """Flush it."""
        await self.coordinator.async_change(self.coordinator.client.flush_cache())


class TelltaleRefreshLists(TelltaleEntity, ButtonEntity):
    """Refreshes every list that is in use and comes from the web."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: TelltaleCoordinator) -> None:
        """Set up the button."""
        super().__init__(coordinator, "refresh_lists")

    async def async_press(self) -> None:
        """Refresh the lists."""
        await self.coordinator.async_change(self._refresh())

    async def _refresh(self) -> None:
        """Refresh each list; one that fails doesn't stop the others."""
        failed = []
        for name, item in (self.coordinator.data.lists or {}).items():
            if not item["enabled"] or not item["source"].startswith("http"):
                continue
            result = await self.coordinator.client.refresh_list(name)
            if not result.get("ok"):
                failed.append(f"{name}: {result.get('detail')}")
        if failed:
            raise TelltaleError("; ".join(failed))
