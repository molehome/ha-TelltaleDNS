"""Selects: YouTube's restriction for each group."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TelltaleConfigEntry, TelltaleCoordinator
from .entity import TelltaleGroupEntity, add_for_each

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TelltaleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the selects."""
    coordinator = entry.runtime_data
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.groups or {},
        lambda name: [TelltaleYoutube(coordinator, name)],
    )


class TelltaleYoutube(TelltaleGroupEntity, SelectEntity):
    """How far YouTube is restricted. TelltaleDNS applies it with safe search only."""

    _attr_options = ["off", "moderate", "strict"]  # noqa: RUF012

    def __init__(self, coordinator: TelltaleCoordinator, group: str) -> None:
        """Set up the select."""
        super().__init__(coordinator, group, "youtube")

    @property
    def available(self) -> bool:
        """Without safe search the setting does nothing."""
        return super().available and bool(self.group_info.get("safeSearch"))

    @property
    def current_option(self) -> str | None:
        """The restriction now."""
        return self.group_info.get("youtubeRestrict")

    async def async_select_option(self, option: str) -> None:
        """Change the restriction."""

        def edit(definition: dict[str, Any]) -> None:
            definition["youtube_restrict"] = option

        await self.coordinator.async_change(
            self.coordinator.client.edit_group(
                self._group, edit, priority=self.group_info.get("priority")
            )
        )
