"""Updates: each node's TelltaleDNS version."""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import (
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import (
    LOCAL_NODE,
    TelltaleConfigEntry,
    TelltaleCoordinator,
    is_installing,
)
from .entity import TelltaleNodeEntity, add_for_each

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TelltaleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the updates."""
    coordinator = entry.runtime_data
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.nodes or [LOCAL_NODE],
        lambda node: [TelltaleUpdate(coordinator, node)],
    )


class TelltaleUpdate(TelltaleNodeEntity, UpdateEntity):
    """A node's version. Only some installs can be updated from here."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_title = "TelltaleDNS"

    def __init__(self, coordinator: TelltaleCoordinator, node_id: str) -> None:
        """Set up the update."""
        super().__init__(coordinator, node_id, "update")

    @property
    def _update(self) -> dict[str, Any]:
        return self.coordinator.data.updates.get(self._node_id, {})

    @property
    def supported_features(self) -> UpdateEntityFeature:
        """Containers are updated by pulling a new image, not from here."""
        if (
            self.coordinator.allow_control
            and self.coordinator.is_admin
            and self._update.get("install") == "native"
            and self._update.get("enabled")
        ):
            return UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
        return UpdateEntityFeature(0)

    @property
    def installed_version(self) -> str | None:
        """The version the node runs."""
        return (
            self.node_info.get("version")
            or self._update.get("version")
            or self.coordinator.data.info.get("version")
        )

    @property
    def latest_version(self) -> str | None:
        """The newest version, if TelltaleDNS's update check knows it."""
        update = self.coordinator.data.info.get("update") or {}
        if update.get("state") == "newer":
            return self.installed_version
        return update.get("latest")

    @property
    def release_url(self) -> str | None:
        """The release notes."""
        return (self.coordinator.data.info.get("update") or {}).get("notesUrl")

    @property
    def in_progress(self) -> bool:
        """Whether the node is installing."""
        return is_installing(self._update)

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        """Ask the node to install the newest version."""
        if target := version or self.latest_version:
            await self.coordinator.async_change(
                self.coordinator.client.install_update(self._node_id, target)
            )
