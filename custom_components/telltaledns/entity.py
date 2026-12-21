"""Shared parts of the TelltaleDNS entities."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.const import CONF_URL
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LOCAL_NODE, TelltaleCoordinator


def current_device_ids(coordinator: TelltaleCoordinator) -> set[tuple[str, str]]:
    """Identifiers of every device that exists now."""
    entry_id = coordinator.config_entry.entry_id
    data = coordinator.data
    return {
        (DOMAIN, entry_id),
        *((DOMAIN, f"{entry_id}_group_{name}") for name in data.groups or {}),
        *((DOMAIN, f"{entry_id}_node_{node}") for node in data.nodes),
    }


def node_name(coordinator: TelltaleCoordinator, node_id: str) -> str:
    """A node's site or pod name, with its ID if another node shares it."""
    nodes = coordinator.data.nodes

    def label(node: dict[str, Any]) -> str:
        return node.get("pod") or node.get("site") or node["nodeId"]

    name = label(nodes[node_id])
    if sum(label(n) == name for n in nodes.values()) > 1:
        return f"{name} {node_id[:6]}"
    return name


@callback
def add_for_each(
    coordinator: TelltaleCoordinator,
    async_add_entities: AddConfigEntryEntitiesCallback,
    keys: Callable[[], Iterable[str]],
    create: Callable[[str], Iterable[Entity]],
) -> None:
    """Add entities for each group, node or list, and for ones that appear later."""
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [key for key in keys() if key not in known]
        if new:
            known.update(new)
            async_add_entities([entity for key in new for entity in create(key)])

    add_new()
    coordinator.config_entry.async_on_unload(coordinator.async_add_listener(add_new))


class TelltaleEntity(CoordinatorEntity[TelltaleCoordinator]):
    """An entity of the whole deployment."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TelltaleCoordinator, key: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="TelltaleDNS",
            entry_type=DeviceEntryType.SERVICE,
            sw_version=coordinator.data.info.get("version"),
            configuration_url=entry.data[CONF_URL],
        )


class TelltaleGroupEntity(CoordinatorEntity[TelltaleCoordinator]):
    """An entity of one device group."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TelltaleCoordinator, group: str, key: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._group = group
        self._attr_translation_key = f"group_{key}"
        self._attr_unique_id = f"{entry_id}_group_{group}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_group_{group}")},
            translation_key="group",
            translation_placeholders={"group": group},
            manufacturer="TelltaleDNS",
            entry_type=DeviceEntryType.SERVICE,
            via_device_id=coordinator.device_id,
        )

    @property
    def available(self) -> bool:
        """Whether the group still exists."""
        return super().available and self._group in (self.coordinator.data.groups or {})

    @property
    def group_info(self) -> dict[str, Any]:
        """The group as TelltaleDNS reports it."""
        return (self.coordinator.data.groups or {})[self._group]


class TelltaleNodeEntity(CoordinatorEntity[TelltaleCoordinator]):
    """An entity of one node. A standalone node is the deployment itself."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: TelltaleCoordinator, node_id: str, key: str
    ) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._node_id = node_id
        self._attr_translation_key = f"node_{key}"
        self._attr_unique_id = f"{entry_id}_node_{node_id}_{key}"
        if node_id == LOCAL_NODE:
            self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry_id)})
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{entry_id}_node_{node_id}")},
                translation_key="node",
                translation_placeholders={"node": node_name(coordinator, node_id)},
                manufacturer="TelltaleDNS",
                entry_type=DeviceEntryType.SERVICE,
                sw_version=coordinator.data.nodes[node_id].get("version"),
                via_device_id=coordinator.device_id,
            )

    @property
    def available(self) -> bool:
        """Whether the node is still part of the deployment."""
        nodes = self.coordinator.data.nodes
        return super().available and (
            self._node_id in nodes if nodes else self._node_id == LOCAL_NODE
        )

    @property
    def node_info(self) -> dict[str, Any]:
        """The cluster's view of the node; empty when standalone."""
        return self.coordinator.data.nodes.get(self._node_id, {})
