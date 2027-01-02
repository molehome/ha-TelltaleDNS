"""Sensors: statistics, health and per-group and per-node numbers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TOP_LISTS
from .coordinator import TelltaleConfigEntry, TelltaleCoordinator, TelltaleData
from .entity import (
    TelltaleEntity,
    TelltaleGroupEntity,
    TelltaleNodeEntity,
    TelltaleUpstreamEntity,
    add_for_each,
)

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class TelltaleSensorDescription(SensorEntityDescription):
    """Describes a sensor of the whole deployment."""

    value: Callable[[TelltaleData], int | float | str | datetime | None]


@dataclass(frozen=True, kw_only=True)
class TelltaleItemSensorDescription(SensorEntityDescription):
    """Describes a sensor of a group or node."""

    field: str


def _typical_latency(data: TelltaleData, path: str) -> float | None:
    """This hour's median for a path, weighted over client protocols.

    Rows are named `<path>/<protocol>`, such as `cache/udp`.
    """
    rows = [
        r
        for r in data.summary.get("latency") or []
        if r["key"].split("/")[0] == path and r["count"]
    ]
    if not rows:
        return None
    return sum(r["p50Ms"] * r["count"] for r in rows) / sum(r["count"] for r in rows)


def _count(key: str, *, enabled: bool = True) -> TelltaleSensorDescription:
    """A total of the last 24 hours. It can fall, so it isn't a running total."""
    return TelltaleSensorDescription(
        key=key,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=enabled,
        value=lambda data: data.summary.get(key),
    )


SENSORS = (
    TelltaleSensorDescription(
        key="health",
        device_class=SensorDeviceClass.ENUM,
        options=["healthy", "degraded", "severe"],
        value=lambda data: data.health.get("level"),
    ),
    _count("queries"),
    _count("blocked"),
    TelltaleSensorDescription(
        key="blocked_percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda data: data.summary.get("blockedPercent"),
    ),
    _count("cached", enabled=False),
    TelltaleSensorDescription(
        key="cache_hit_percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda data: data.summary.get("cacheHitPercent"),
    ),
    _count("forwarded", enabled=False),
    _count("nxdomain", enabled=False),
    _count("servfail", enabled=False),
    TelltaleSensorDescription(
        key="active_clients",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda data: data.summary.get("activeClients"),
    ),
    TelltaleSensorDescription(
        key="upstream_latency",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda data: _typical_latency(data, "upstream"),
    ),
    TelltaleSensorDescription(
        key="cache_latency",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_registry_enabled_default=False,
        value=lambda data: _typical_latency(data, "cache"),
    ),
    TelltaleSensorDescription(
        key="filter_names",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.info.get("filterNames"),
    ),
)

ANOMALIES = TelltaleSensorDescription(
    key="anomalies",
    state_class=SensorStateClass.MEASUREMENT,
    value=lambda data: (
        None
        if data.anomalies is None
        else sum(not a.get("informational") for a in data.anomalies)
    ),
)

ALERTS = TelltaleSensorDescription(
    key="alerts",
    state_class=SensorStateClass.MEASUREMENT,
    value=lambda data: None if data.alerts is None else len(data.alerts),
)

PAUSED_UNTIL = TelltaleSensorDescription(
    key="paused_until",
    device_class=SensorDeviceClass.TIMESTAMP,
    value=lambda data: data.paused_until(),
)

GROUP_SENSORS = tuple(
    TelltaleItemSensorDescription(
        key=key,
        field=name,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    )
    for key, name in (
        ("queries", "queries24h"),
        ("blocked", "blocked24h"),
        ("devices", "devicesThisHour"),
    )
)

NODE_SENSORS = (
    TelltaleItemSensorDescription(
        key="qps",
        field="qps",
        native_unit_of_measurement="q/s",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    TelltaleItemSensorDescription(
        key="servfail_percent",
        field="servfailPercent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    TelltaleItemSensorDescription(
        key="upstream_p90",
        field="upstreamP90Ms",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TelltaleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    data = coordinator.data
    descriptions = list(SENSORS)
    if data.anomalies is not None:
        async_add_entities([TelltaleAnomaliesSensor(coordinator, ANOMALIES)])
    if data.blocking is not None:
        descriptions.append(PAUSED_UNTIL)
    async_add_entities(TelltaleSensor(coordinator, d) for d in descriptions)
    # The same permission reads both, and only the alerts can be unknown for a while.
    if data.upstreams is not None:
        async_add_entities([TelltaleAlertsSensor(coordinator, ALERTS)])
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.upstreams or {},
        lambda name: [TelltaleUpstreamLatency(coordinator, name)],
    )
    if coordinator.top_lists:
        async_add_entities(TelltaleTopSensor(coordinator, kind) for kind in TOP_LISTS)
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.groups or {},
        lambda name: [TelltaleGroupSensor(coordinator, name, d) for d in GROUP_SENSORS],
    )
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.nodes,
        lambda node: [TelltaleNodeSensor(coordinator, node, d) for d in NODE_SENSORS],
    )


class TelltaleSensor(TelltaleEntity, SensorEntity):
    """A sensor of the whole deployment."""

    entity_description: TelltaleSensorDescription
    # Reasons can name devices and nodes: show them, but keep no history.
    _unrecorded_attributes = frozenset({"reasons", "nodes_not_answering"})

    def __init__(
        self, coordinator: TelltaleCoordinator, description: TelltaleSensorDescription
    ) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int | float | str | datetime | None:
        """The current value."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Why the health isn't good."""
        if self.entity_description.key != "health":
            return None
        health = self.coordinator.data.health
        return {
            "reasons": [r["summary"] for r in health.get("reasons") or []],
            "nodes_not_answering": health.get("missingNodes") or [],
        }


class TelltaleAnomaliesSensor(TelltaleSensor):
    """How many anomalies nobody has acknowledged, and which."""

    # They name devices and domains: show them, but keep no history.
    _unrecorded_attributes = frozenset({"findings", "relearning"})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The anomalies, and the devices that are learning again."""
        return {
            "findings": self.coordinator.findings,
            "relearning": self.coordinator.relearning,
        }


class TelltaleAlertsSensor(TelltaleSensor):
    """How many of TelltaleDNS's own alerts are firing, and which."""

    # They can name devices, nodes and domains: show them, but keep no history.
    _unrecorded_attributes = frozenset({"alerts"})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The alerts."""
        return {
            "alerts": [
                {key: alert.get(key) for key in ("rule", "subject", "summary")}
                for alert in self.coordinator.data.alerts or []
            ]
        }


class TelltaleUpstreamLatency(TelltaleUpstreamEntity, SensorEntity):
    """How long an upstream server takes to answer."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MILLISECONDS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: TelltaleCoordinator, name: str) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, name, "latency")
        self._attr_translation_key = "upstream_latency_each"

    @property
    def native_value(self) -> float | None:
        """The smoothed answer time, once it has answered something."""
        if self.upstream["requests"] <= self.upstream["failures"]:
            return None
        return self.upstream["latencyEwmaMs"]


class TelltaleTopSensor(TelltaleEntity, SensorEntity):
    """The busiest devices or domains. Its value is the first one's queries."""

    # Names of devices and domains: show them, but keep no history.
    _unrecorded_attributes = frozenset({"top"})

    def __init__(self, coordinator: TelltaleCoordinator, kind: str) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, f"top_{kind}")
        self._kind = kind

    @property
    def available(self) -> bool:
        """Whether the list could be read."""
        return super().available and self._kind in self.coordinator.data.top

    @property
    def _items(self) -> list[dict[str, Any]]:
        return self.coordinator.data.top.get(self._kind, [])

    @property
    def native_value(self) -> int:
        """How many queries the first one accounts for."""
        return self._items[0]["count"] if self._items else 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The list, busiest first."""
        return {
            "top": [
                {"name": i.get("name") or i["key"], "queries": i["count"]}
                for i in self._items
            ]
        }


class TelltaleGroupSensor(TelltaleGroupEntity, SensorEntity):
    """A number about one group."""

    entity_description: TelltaleItemSensorDescription

    def __init__(
        self,
        coordinator: TelltaleCoordinator,
        group: str,
        description: TelltaleItemSensorDescription,
    ) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, group, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int | float | None:
        """The current value."""
        return self.group_info.get(self.entity_description.field)


class TelltaleNodeSensor(TelltaleNodeEntity, SensorEntity):
    """A number about one node."""

    entity_description: TelltaleItemSensorDescription

    def __init__(
        self,
        coordinator: TelltaleCoordinator,
        node_id: str,
        description: TelltaleItemSensorDescription,
    ) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, node_id, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """A node that is down reports nothing."""
        return super().available and bool(self.node_info.get("up"))

    @property
    def native_value(self) -> int | float | None:
        """The current value."""
        return self.node_info.get(self.entity_description.field)
