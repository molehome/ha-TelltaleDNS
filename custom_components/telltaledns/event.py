"""Event: a device started behaving unusually."""

from __future__ import annotations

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
    _unrecorded_attributes = frozenset({"device", "address", "domain", "detail"})

    def __init__(self, coordinator: TelltaleCoordinator) -> None:
        """Set up the event."""
        super().__init__(coordinator, "anomaly")

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire for each finding that is new in this reading."""
        if self.coordinator.last_update_success:
            for finding in self.coordinator.data.new_anomalies:
                kind = finding["kind"]
                self._trigger_event(
                    kind if kind in ANOMALY_KINDS else "other",
                    {
                        "device": finding.get("clientName") or finding["client"],
                        "address": finding["client"],
                        "domain": finding.get("domain"),
                        "detail": finding["detail"],
                        "started": finding["windowStart"],
                    },
                )
                self.async_write_ha_state()
        super()._handle_coordinator_update()
