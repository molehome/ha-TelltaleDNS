"""Switches: blocking, safe search, services, filter lists and maintenance."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN, SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DEFAULT_DRILL_SECONDS, DOMAIN
from .coordinator import LOCAL_NODE, TelltaleConfigEntry, TelltaleCoordinator
from .entity import (
    TelltaleEntity,
    TelltaleGroupEntity,
    TelltaleNodeEntity,
    add_for_each,
)

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TelltaleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    coordinator = entry.runtime_data

    def group_switches(name: str) -> list[SwitchEntity]:
        switches: list[SwitchEntity] = [TelltaleGroupSafeSearch(coordinator, name)]
        if coordinator.data.blocking is not None:
            switches.append(TelltaleGroupBlocking(coordinator, name))
        return switches

    if coordinator.data.blocking is not None:
        async_add_entities([TelltaleBlocking(coordinator)])
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.groups or {},
        group_switches,
    )
    _follow_services(hass, coordinator, async_add_entities)
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.lists or {},
        lambda name: [TelltaleList(coordinator, name)],
    )
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.nodes or [LOCAL_NODE],
        lambda node: [TelltaleMaintenance(coordinator, node)],
    )
    # Without a second node, a drill would be an outage.
    add_for_each(
        coordinator,
        async_add_entities,
        lambda: coordinator.data.nodes if len(coordinator.data.nodes) > 1 else [],
        lambda node: [TelltaleDrill(coordinator, node)],
    )


@callback
def _follow_services(
    hass: HomeAssistant,
    coordinator: TelltaleCoordinator,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Keep one switch for each group and chosen service, while the service exists.

    People can rename and delete services of their own.
    """
    entry_id = coordinator.config_entry.entry_id
    shown: set[tuple[str, str]] = set()

    @callback
    def follow() -> None:
        groups = coordinator.data.groups or {}
        new = []
        for service_id in coordinator.service_ids:
            if coordinator.has_service(service_id):
                pairs = {(group, service_id) for group in groups} - shown
                new += sorted(pairs)
                continue
            registry = er.async_get(hass)
            shown.difference_update({p for p in shown if p[1] == service_id})
            # Also those of a service that was deleted while this wasn't running.
            for item in er.async_entries_for_config_entry(registry, entry_id):
                if item.domain == SWITCH_DOMAIN and any(
                    item.unique_id == _service_unique_id(entry_id, group, service_id)
                    for group in groups
                ):
                    registry.async_remove(item.entity_id)
        if new:
            shown.update(new)
            async_add_entities(
                [TelltaleGroupService(coordinator, *pair) for pair in new]
            )

    follow()
    coordinator.config_entry.async_on_unload(coordinator.async_add_listener(follow))


def _service_unique_id(entry_id: str, group: str, service_id: str) -> str:
    return f"{entry_id}_group_{group}_service_{service_id}"


class TelltaleSwitch(SwitchEntity):
    """Explains when an action is used on the wrong switch."""

    async def async_pause_blocking(self, duration: timedelta) -> None:
        """Only blocking switches can be paused."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_a_blocking_switch"
        )

    async def async_allow_domain(self, **kwargs: Any) -> None:
        """Only blocking switches take domain rules."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_a_blocking_switch"
        )

    async_block_domain = async_allow_domain
    async_remove_domain_rule = async_allow_domain

    async def async_start_maintenance(
        self, duration: timedelta | None = None, reason: str | None = None
    ) -> None:
        """Only maintenance switches can start maintenance."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_a_maintenance_switch"
        )

    async def async_start_drill(
        self, duration: timedelta | None = None, group: str | None = None
    ) -> None:
        """Only failover drill switches can start a drill."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_a_drill_switch"
        )


class TelltaleDomainRules(TelltaleSwitch):
    """The domain rules of a blocking switch, for whoever that switch is about."""

    coordinator: TelltaleCoordinator
    # None is everyone.
    _group: str | None = None

    async def async_allow_domain(
        self,
        domain: str,
        device: str | None = None,
        duration: timedelta | None = None,
        note: str | None = None,
    ) -> None:
        """Allow a domain, whatever the filter lists say."""
        await self.coordinator.async_set_rule(
            action="allow",
            domain=domain,
            group=self._group,
            device=device,
            duration=duration,
            note=note,
        )

    async def async_block_domain(
        self,
        domain: str,
        device: str | None = None,
        duration: timedelta | None = None,
        note: str | None = None,
    ) -> None:
        """Block a domain."""
        await self.coordinator.async_set_rule(
            action="block",
            domain=domain,
            group=self._group,
            device=device,
            duration=duration,
            note=note,
        )

    async def async_remove_domain_rule(
        self, domain: str, device: str | None = None
    ) -> None:
        """Let the filter lists decide again."""
        await self.coordinator.async_remove_rule(domain, self._group, device)


class TelltaleBlocking(TelltaleEntity, TelltaleDomainRules):
    """Blocking for everyone. Off is a pause: TelltaleDNS always turns it back on."""

    def __init__(self, coordinator: TelltaleCoordinator) -> None:
        """Set up the switch."""
        super().__init__(coordinator, "blocking")

    @property
    def is_on(self) -> bool:
        """Whether nothing is paused for everyone."""
        return self.coordinator.data.paused_until() is None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """End every pause, the groups' included."""
        await self.coordinator.async_change(self.coordinator.client.resume())

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Pause for the time set in the options."""
        await self.async_pause_blocking(
            timedelta(minutes=self.coordinator.pause_minutes)
        )

    async def async_pause_blocking(self, duration: timedelta) -> None:
        """Pause for a given time."""
        await self.coordinator.async_change(
            self.coordinator.client.pause(_minutes(duration))
        )


class TelltaleGroupBlocking(TelltaleGroupEntity, TelltaleDomainRules):
    """Blocking for one group."""

    _unrecorded_attributes = frozenset({"paused_until"})

    def __init__(self, coordinator: TelltaleCoordinator, group: str) -> None:
        """Set up the switch."""
        super().__init__(coordinator, group, "blocking")

    @property
    def is_on(self) -> bool:
        """Whether blocking isn't paused for the group."""
        return self.coordinator.data.paused_until(self._group) is None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """When blocking is back."""
        return {"paused_until": self.coordinator.data.paused_until(self._group)}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """End the group's pause."""
        if self.coordinator.data.paused_until() is not None:
            # Ending the group's pause wouldn't turn its blocking back on.
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="paused_for_everyone"
            )
        await self.coordinator.async_change(self.coordinator.client.resume(self._group))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Pause for the time set in the options."""
        await self.async_pause_blocking(
            timedelta(minutes=self.coordinator.pause_minutes)
        )

    async def async_pause_blocking(self, duration: timedelta) -> None:
        """Pause for a given time."""
        await self.coordinator.async_change(
            self.coordinator.client.pause(_minutes(duration), self._group)
        )


class TelltaleGroupSafeSearch(TelltaleGroupEntity, TelltaleSwitch):
    """Safe search for one group."""

    def __init__(self, coordinator: TelltaleCoordinator, group: str) -> None:
        """Set up the switch."""
        super().__init__(coordinator, group, "safe_search")

    @property
    def is_on(self) -> bool:
        """Whether safe search is on."""
        return bool(self.group_info.get("safeSearch"))

    async def _set(self, value: bool) -> None:
        def edit(definition: dict[str, Any]) -> None:
            definition["safe_search"] = value

        await self.coordinator.async_change(
            self.coordinator.client.edit_group(
                self._group, edit, priority=self.group_info.get("priority")
            )
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn safe search on."""
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn safe search off."""
        await self._set(False)


class TelltaleGroupService(TelltaleGroupEntity, TelltaleSwitch):
    """Whether a group blocks one service, such as TikTok."""

    def __init__(
        self, coordinator: TelltaleCoordinator, group: str, service_id: str
    ) -> None:
        """Set up the switch."""
        super().__init__(coordinator, group, f"service_{service_id}")
        self._service_id = service_id
        self._attr_translation_key = "group_service"
        self._attr_translation_placeholders = {"service": self._service_name}

    @property
    def _service_name(self) -> str:
        return self.coordinator.service_names.get(self._service_id, self._service_id)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Follow a new name."""
        if self.translation_placeholders["service"] != self._service_name:
            self._attr_translation_placeholders = {"service": self._service_name}
            # Home Assistant keeps the name until told otherwise.
            self.__dict__.pop("name", None)
            er.async_get(self.hass).async_update_entity(
                self.entity_id, original_name=self.name
            )
        super()._handle_coordinator_update()

    @property
    def is_on(self) -> bool:
        """Whether the service is blocked."""
        return self._service_id in (self.group_info.get("blockedServices") or [])

    async def _set(self, block: bool) -> None:
        def edit(definition: dict[str, Any]) -> None:
            services = [
                s
                for s in definition.get("blocked_services") or []
                if s != self._service_id
            ]
            if block:
                services.append(self._service_id)
            definition["blocked_services"] = services

        await self.coordinator.async_change(
            self.coordinator.client.edit_group(
                self._group, edit, priority=self.group_info.get("priority")
            )
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Block the service."""
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Allow the service."""
        await self._set(False)


class TelltaleList(TelltaleEntity, TelltaleSwitch):
    """Whether a filter list is used."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: TelltaleCoordinator, name: str) -> None:
        """Set up the switch."""
        super().__init__(coordinator, f"list_{name}")
        self._list = name
        self._attr_translation_key = "list"
        self._attr_translation_placeholders = {"list": name}

    @property
    def available(self) -> bool:
        """Whether the list still exists."""
        return super().available and self._list in (self.coordinator.data.lists or {})

    @property
    def is_on(self) -> bool:
        """Whether the list is enabled."""
        return bool((self.coordinator.data.lists or {})[self._list]["enabled"])

    async def _set(self, value: bool) -> None:
        def edit(definition: dict[str, Any]) -> None:
            definition["enabled"] = value

        await self.coordinator.async_change(
            self.coordinator.client.edit_list(self._list, edit)
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Use the list."""
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop using the list."""
        await self._set(False)


class TelltaleMaintenance(TelltaleNodeEntity, TelltaleSwitch):
    """A node's maintenance window. It ends by itself."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: TelltaleCoordinator, node_id: str) -> None:
        """Set up the switch."""
        super().__init__(coordinator, node_id, "maintenance")

    @property
    def is_on(self) -> bool:
        """Whether the node is in maintenance."""
        return self.coordinator.data.maintenance(self._node_id) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """When it ends, and why it was started."""
        window = self.coordinator.data.maintenance(self._node_id) or {}
        return {"until": window.get("until"), "reason": window.get("reason")}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start maintenance for the node's own default time."""
        await self.async_start_maintenance()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """End maintenance."""
        await self.coordinator.async_change(
            self.coordinator.client.end_maintenance(self._node_id)
        )

    async def async_start_maintenance(
        self, duration: timedelta | None = None, reason: str | None = None
    ) -> None:
        """Start maintenance for a given time."""
        seconds = None if duration is None else int(duration.total_seconds())
        await self.coordinator.async_change(
            self.coordinator.client.start_maintenance(self._node_id, seconds, reason)
        )


class TelltaleDrill(TelltaleNodeEntity, TelltaleSwitch):
    """A drill: the node really stops answering, and comes back by itself."""

    _attr_entity_category = EntityCategory.CONFIG
    # It takes DNS away from devices without a second server: off unless wanted.
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: TelltaleCoordinator, node_id: str) -> None:
        """Set up the switch."""
        super().__init__(coordinator, node_id, "drill")

    @property
    def is_on(self) -> bool:
        """Whether a drill is running on the node."""
        return self.coordinator.data.drill(self._node_id) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """When the node answers again."""
        window = self.coordinator.data.drill(self._node_id) or {}
        return {"until": window.get("until")}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Stop answering for a minute."""
        await self.async_start_drill()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Answer again now."""
        await self.coordinator.async_change(
            self.coordinator.client.end_drill(self._node_id)
        )

    async def async_start_drill(
        self, duration: timedelta | None = None, group: str | None = None
    ) -> None:
        """Stop answering everyone, or one group, for a given time."""
        seconds = int(duration.total_seconds()) if duration else DEFAULT_DRILL_SECONDS
        await self.coordinator.async_start_drill(self._node_id, seconds, group)


def _minutes(duration: timedelta) -> int:
    """Whole minutes, rounded up."""
    return -int(-duration.total_seconds() // 60)
