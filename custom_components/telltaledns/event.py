"""Event: a device started behaving unusually."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ANOMALY_KINDS
from .coordinator import TelltaleConfigEntry, TelltaleCoordinator
from .entity import TelltaleEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TelltaleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the event."""
    if entry.runtime_data.data.anomalies is not None:
        async_add_entities([TelltaleAnomaly(entry.runtime_data)])


class TelltaleAnomaly(TelltaleEntity, EventEntity):
    """Fires once for each new device anomaly."""

    _attr_event_types = ANOMALY_KINDS
    # These say what a person's device looked up: usable in automations, but not
    # written to the history.
    _unrecorded_attributes = frozenset(
        {"finding_id", "device", "address", "domain", "detail"}
    )

    def __init__(self, coordinator: TelltaleCoordinator) -> None:
        """Set up the event."""
        super().__init__(coordinator, "anomaly")

    async def async_acknowledge_anomalies(
        self, finding_id: list[str] | None = None, note: str | None = None
    ) -> None:
        """Mark anomalies as seen in TelltaleDNS."""
        await self.coordinator.async_acknowledge(finding_id, note)

    async def async_mute_anomalies(
        self,
        kind: list[str],
        device: list[str] | None = None,
        group: list[str] | None = None,
        duration: timedelta | None = None,
        note: str | None = None,
    ) -> None:
        """Stop kinds of anomaly from counting for some devices or groups."""
        await self.coordinator.async_mute(
            device or [], group or [], kind, duration, note
        )

    async def async_unmute_anomalies(
        self,
        kind: list[str],
        device: list[str] | None = None,
        group: list[str] | None = None,
    ) -> None:
        """Remove a mute made with the action above."""
        await self.coordinator.async_unmute(device or [], group or [], kind)

    async def async_relearn_device(self, device: str, note: str | None = None) -> None:
        """Learn a device's usual traffic again, after it changed for good."""
        await self.coordinator.async_relearn(device, note)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire for each finding that is new in this reading."""
        if self.coordinator.last_update_success:
            for finding in self.coordinator.data.new_anomalies:
                kind = finding["kind"]
                self._trigger_event(
                    kind if kind in ANOMALY_KINDS else "other",
                    {
                        "finding_id": finding["id"],
                        "device": finding.get("clientName") or finding["client"],
                        "address": finding["client"],
                        "domain": finding.get("domain"),
                        "detail": finding["detail"],
                        "started": finding["windowStart"],
                        "repeat": finding["repeat"],
                    },
                )
                self.async_write_ha_state()
        super()._handle_coordinator_update()
