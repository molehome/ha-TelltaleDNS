"""Binary sensors: is each node serving, and is blocking on."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TelltaleConfigEntry, TelltaleCoordinator
from .entity import (
    TelltaleEntity,
    TelltaleGroupEntity,
    TelltaleNodeEntity,
    add_for_each,
    shares_label,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TelltaleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    coordinator = entry.runtime_data
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.nodes,
        lambda node: [TelltaleServing(coordinator, node)],
    )
    # With control allowed, blocking is a switch instead.
    if not coordinator.allow_control and coordinator.data.blocking is not None:
        async_add_entities([TelltaleBlockingState(coordinator)])
        add_for_each(
            coordinator,
            async_add_entities,
            lambda: coordinator.data.groups or {},
            lambda name: [TelltaleGroupBlockingState(coordinator, name)],
        )


class TelltaleServing(TelltaleNodeEntity, BinarySensorEntity):
    """Whether a node is up and answering DNS."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _unrecorded_attributes = frozenset({"reasons"})

    def __init__(self, coordinator: TelltaleCoordinator, node_id: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator, node_id, "serving")

    @property
    def is_on(self) -> bool:
        """Whether the node serves DNS."""
        return bool(self.node_info.get("up") and self.node_info.get("ready"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The node's part in the cluster, and anything wrong with it."""
        names = {self._node_id}
        # Reasons name a node by its site or pod. When nodes share that name, don't
        # blame one that is serving for another that isn't.
        if not self.is_on or not shares_label(self.coordinator, self._node_id):
            names |= {self.node_info.get("site"), self.node_info.get("pod")} - {None}
        return {
            "role": self.node_info.get("role"),
            "reasons": [
                r["summary"]
                for r in self.coordinator.data.health.get("reasons") or []
                if r.get("node") in names
            ],
        }


class TelltaleBlockingState(TelltaleEntity, BinarySensorEntity):
    """Whether blocking is on for everyone."""

    def __init__(self, coordinator: TelltaleCoordinator) -> None:
        """Set up the entity."""
        super().__init__(coordinator, "blocking_state")

    @property
    def is_on(self) -> bool:
        """Whether nothing is paused for everyone."""
        return self.coordinator.data.paused_until() is None


class TelltaleGroupBlockingState(TelltaleGroupEntity, BinarySensorEntity):
    """Whether blocking is on for a group."""

    def __init__(self, coordinator: TelltaleCoordinator, group: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator, group, "blocking_state")

    @property
    def is_on(self) -> bool:
        """Whether blocking isn't paused for the group."""
        return self.coordinator.data.paused_until(self._group) is None
