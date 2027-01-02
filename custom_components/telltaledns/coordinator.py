"""Polls TelltaleDNS for every entity."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    TelltaleAuthError,
    TelltaleClient,
    TelltaleError,
    TelltaleForbiddenError,
    TelltaleIncompleteError,
    TelltaleNotFoundError,
    check_relearn,
    entry_name,
)
from .const import (
    CONF_ALLOW_CONTROL,
    CONF_PAUSE_MINUTES,
    CONF_SERVICES,
    CONF_TOP_LISTS,
    DEFAULT_PAUSE_MINUTES,
    DOMAIN,
    LOGGER,
    MAX_FINDINGS,
    RELEARN_HOURS,
    RELEARNED_KINDS,
    SCAN_INTERVAL,
    SLOW_INTERVAL,
    STORAGE_VERSION,
    TOP_LENGTH,
    TOP_LISTS,
)

type TelltaleConfigEntry = ConfigEntry[TelltaleCoordinator]

LOCAL_NODE = "local"
MAX_SEEN_ANOMALIES = 5000
REPEAT_WITHIN = timedelta(hours=24)
# How TelltaleDNS starts the reason of a maintenance window that is a drill.
DRILL_REASON = "failover drill"


@dataclass(slots=True)
class TelltaleData:
    """One reading. None means the token may not read it, or it isn't there."""

    health: dict[str, Any]
    summary: dict[str, Any]
    info: dict[str, Any]
    blocking: list[dict[str, Any]] | None = None
    groups: dict[str, dict[str, Any]] | None = None
    lists: dict[str, dict[str, Any]] | None = None
    anomalies: list[dict[str, Any]] | None = None
    # By name, as the node that answered sees them.
    upstreams: dict[str, dict[str, Any]] | None = None
    # Alerts firing now. None also when the node that checks them can't be reached.
    alerts: list[dict[str, Any]] | None = None
    # By node ID; empty on a standalone node.
    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    updates: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The busiest devices and domains, by kind; empty unless turned on.
    top: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # Anomalies first seen in this reading, oldest first.
    new_anomalies: list[dict[str, Any]] = field(default_factory=list)

    def paused_until(self, group: str | None = None) -> datetime | None:
        """When blocking is back for everyone, or for one group.

        A pause for everyone also covers each group. With nodes that differ, the
        latest end counts: until then some queries aren't filtered.
        """
        ends = [
            end
            for node in self.blocking or []
            for pause in node.get("pauses") or []
            if pause.get("group") in (None, group)
            and (end := dt_util.parse_datetime(pause["until"]))
        ]
        return max(ends, default=None)

    def maintenance(self, node_id: str) -> dict[str, Any] | None:
        """A node's maintenance window, while it has one that isn't a drill."""
        window = self._window(node_id)
        return None if window and _is_drill(window) else window

    def drill(self, node_id: str) -> dict[str, Any] | None:
        """A node's failover drill, while one runs."""
        window = self._window(node_id)
        return window if window and _is_drill(window) else None

    def _window(self, node_id: str) -> dict[str, Any] | None:
        if node_id != LOCAL_NODE:
            return self.nodes.get(node_id, {}).get("maintenance")
        windows = self.health.get("maintenance") or []
        return windows[0] if windows else None


def relearn_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Where the relearned devices are kept over a restart."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}", private=True)


class TelltaleCoordinator(DataUpdateCoordinator[TelltaleData]):
    """Reads everything from one TelltaleDNS node or cluster."""

    config_entry: TelltaleConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: TelltaleConfigEntry,
        client: TelltaleClient,
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self.allow_control: bool = entry.options.get(CONF_ALLOW_CONTROL, False)
        self.pause_minutes = int(
            entry.options.get(CONF_PAUSE_MINUTES, DEFAULT_PAUSE_MINUTES)
        )
        self.service_ids: list[str] = entry.options.get(CONF_SERVICES, [])
        self.top_lists: bool = entry.options.get(CONF_TOP_LISTS, False)
        # The services TelltaleDNS can block, by ID.
        self.service_names: dict[str, str] = {}
        # Whether a chosen service missing from those was deleted, and isn't just unread.
        self._services_complete = False
        self.is_admin = False
        # What each node calls itself, for those Home Assistant has the address of.
        self.node_names: dict[str, str] = {}
        # The device everything else hangs off; set before the platforms load.
        self.device_id = ""
        self._slow_due: datetime | None = None
        self._store: Store[dict[str, Any]] = relearn_store(hass, entry.entry_id)
        # Since and until when each relearned device is learning, by address.
        self._relearns: dict[str, tuple[str, str]] = {}
        # None until the first reading: what is already there isn't new.
        self._seen_anomalies: dict[str, None] | None = None
        # When each device, kind and domain last had a finding that wasn't a repeat.
        self._last_original: dict[tuple[str, str, str | None], datetime] = {}

    async def _async_setup(self) -> None:
        """Read what doesn't change while running."""
        self._relearns = (await self._store.async_load() or {}).get("relearns", {})
        try:
            self.is_admin = (await self.client.me()).get("role") == "admin"
            self.node_names = await self.client.node_names()
        except TelltaleAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except TelltaleError as err:
            raise UpdateFailed(str(err)) from err

    @staticmethod
    async def _optional[T](request: Awaitable[T]) -> T | None:
        """Allow for a token without the permission, or an older TelltaleDNS."""
        try:
            return await request
        except TelltaleForbiddenError, TelltaleNotFoundError:
            return None

    async def _async_update_data(self) -> TelltaleData:
        """Read the current state."""
        now = dt_util.utcnow()
        slow = self.data is None or self._slow_due is None or now >= self._slow_due
        if slow:
            self.client.prefer_first()
        client = self.client
        try:
            (
                health,
                summary,
                blocking,
                groups,
                cluster,
                anomalies,
                upstreams,
                alerts,
            ) = await asyncio.gather(
                client.health(),
                client.summary(),
                self._optional(client.blocking()),
                self._optional(client.groups()),
                self._optional(client.cluster()),
                self._optional(client.anomalies()),
                self._optional(client.upstreams()),
                self._optional(client.alerts()),
            )
            if slow:
                info, lists = await asyncio.gather(
                    client.info(), self._optional(client.lists())
                )
        except TelltaleAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except TelltaleError as err:
            raise UpdateFailed(str(err)) from err

        view = cluster or {}
        data = TelltaleData(
            health=health,
            summary=summary,
            info=info if slow else self.data.info,
            blocking=blocking,
            groups=_by(groups, "name"),
            lists=_by(lists, "name") if slow else self.data.lists,
            anomalies=anomalies,
            upstreams=_by(upstreams, "name"),
            alerts=alerts,
            nodes=_by(
                [
                    n
                    for n in view.get("nodes") or []
                    # Short-lived pods come and go; witnesses serve no DNS.
                    if not n.get("ephemeral") and not n.get("witness")
                ],
                "nodeId",
            )
            or {},
        )
        data.updates = await self._updates(data) if slow else self.data.updates
        data.top = await self._top() if slow else self.data.top
        if slow:
            await self._read_services()
            # Follow an installation closely; otherwise look now and then.
            self._slow_due = (
                None
                if any(is_installing(u) for u in data.updates.values())
                else now + SLOW_INTERVAL
            )
        data.new_anomalies = self._new_anomalies(data.anomalies)
        return data

    async def _updates(self, data: TelltaleData) -> dict[str, dict[str, Any]]:
        """Read each node's update state; a node that is down has none."""

        async def read(node_id: str) -> dict[str, Any] | None:
            try:
                return await self.client.node_update(node_id)
            except TelltaleError:
                return None

        ids = list(data.nodes) or [LOCAL_NODE]
        results = await asyncio.gather(*(read(i) for i in ids))
        return {i: r for i, r in zip(ids, results, strict=True) if r}

    async def _read_services(self) -> None:
        """Read the services' names, which change for those people define themselves.

        If that fails, the names from last time still do.
        """
        if not self.allow_control or not self.service_ids:
            return
        try:
            services = await self.client.services()
        except TelltaleError as err:
            LOGGER.debug("Can't read the services: %s", err)
            return
        self.service_names = {s["id"]: s["name"] for s in services}
        # Before 0.15.0 there is no `source`, and no services of people's own: while a
        # cluster is upgraded, the older node's answer mustn't count as a deletion.
        self._services_complete = any(s.get("source") for s in services)

    def has_service(self, service_id: str) -> bool:
        """Whether a service exists, as far as can be told."""
        return service_id in self.service_names or not self._services_complete

    async def _top(self) -> dict[str, list[dict[str, Any]]]:
        """Read the top lists. They're extra: without them the rest still works."""

        async def read(kind: str) -> list[dict[str, Any]] | None:
            try:
                return await self.client.top(kind, TOP_LENGTH)
            except TelltaleError as err:
                LOGGER.debug("Can't read the top %s: %s", kind, err)
                return None

        if not self.top_lists:
            return {}
        results = await asyncio.gather(*(read(kind) for kind in TOP_LISTS))
        return {
            kind: items
            for kind, items in zip(TOP_LISTS, results, strict=True)
            if items is not None
        }

    @callback
    def _new_anomalies(
        self, anomalies: list[dict[str, Any]] | None
    ) -> list[dict[str, Any]]:
        """Return findings not seen before, oldest first, and mark the repeats."""
        if anomalies is None:
            return []
        first = self._seen_anomalies is None
        seen = self._seen_anomalies = self._seen_anomalies or {}
        new = []
        for finding in reversed(anomalies):
            if finding["id"] in seen:
                continue
            seen[finding["id"]] = None
            # `informational` findings are things to see, not anomalies.
            if finding.get("informational"):
                continue
            repeat = self._is_repeat(finding)
            if not first:
                new.append({**finding, "repeat": repeat})
        while len(seen) > MAX_SEEN_ANOMALIES:
            del seen[next(iter(seen))]
        return new

    def _is_repeat(self, finding: dict[str, Any]) -> bool:
        """Whether the same thing was already found in the last 24 hours.

        TelltaleDNS raises a finding for every hour that something goes on. Counting
        from the last one that wasn't a repeat brings a reminder once a day.
        """
        start = dt_util.parse_datetime(finding["windowStart"])
        if start is None:
            return False
        key = (finding["client"], finding["kind"], finding.get("domain"))
        last = self._last_original.pop(key, None)
        repeat = last is not None and abs(start - last) < REPEAT_WITHIN
        self._last_original[key] = last if repeat else start
        while len(self._last_original) > MAX_SEEN_ANOMALIES:
            del self._last_original[next(iter(self._last_original))]
        return repeat

    async def async_acknowledge(
        self, ids: list[str] | None = None, note: str | None = None
    ) -> None:
        """Mark the given anomalies, or every one that is waiting, as seen."""
        self._require_control()
        if ids is None:
            ids = [a["id"] for a in (self.data.anomalies if self.data else None) or []]
        if ids:
            await self.async_change(self.client.acknowledge(ids, note))

    async def async_mute(
        self,
        devices: list[str],
        groups: list[str],
        kinds: list[str],
        duration: timedelta | None,
        note: str | None,
    ) -> None:
        """Stop kinds of anomaly from counting for some devices or groups."""
        name = self._mute_name(devices, groups, kinds)
        mute: dict[str, Any] = {
            "kinds": kinds,
            "note": note or "Muted from Home Assistant",
        }
        if devices:
            mute["devices"] = devices
        if groups:
            mute["groups"] = groups
        if duration:
            end = (dt_util.utcnow() + duration).replace(microsecond=0)
            mute["expires"] = end.isoformat().replace("+00:00", "Z")
        await self.async_change(self.client.set_mute(name, mute))

    async def async_unmute(
        self, devices: list[str], groups: list[str], kinds: list[str]
    ) -> None:
        """Remove the mute that was made for exactly these."""
        name = self._mute_name(devices, groups, kinds)
        await self.async_change(self.client.delete_mute(name))

    async def async_relearn(self, device: str, note: str | None = None) -> None:
        """Have TelltaleDNS learn a device's usual traffic again."""
        self._require_control()

        async def relearn() -> None:
            result = await self.client.relearn(device, note)
            if result.get("applied"):
                # Also when only some nodes did it: there it is learning now.
                await self._remember_relearn(device, result)
            check_relearn(result)

        await self.async_change(relearn())

    async def _remember_relearn(self, device: str, result: dict[str, Any]) -> None:
        """Keep until when a device is learning. TelltaleDNS doesn't tell afterwards."""
        now = dt_util.utcnow().replace(microsecond=0)
        hours = (result.get("quiet") or {}).get("rateSpikeHours") or RELEARN_HOURS
        addresses = {
            address
            for node in result.get("nodes") or []
            for address in node.get("devices") or []
        } or {device}
        times = (now.isoformat(), (now + timedelta(hours=hours)).isoformat())
        self._relearns = {
            **self._current_relearns(),
            **dict.fromkeys(sorted(addresses), times),
        }
        await self._store.async_save({"relearns": self._relearns})

    def _current_relearns(self) -> dict[str, tuple[str, str]]:
        """Since and until when, by address, for the devices that are learning now."""
        now = dt_util.utcnow()
        return {
            address: (since, until)
            for address, (since, until) in self._relearns.items()
            if (end := dt_util.parse_datetime(until)) and end > now
        }

    @property
    def relearning(self) -> list[dict[str, str]]:
        """The devices that were relearned from here and are still learning."""
        return [
            {"address": address, "since": since, "until": until}
            for address, (since, until) in self._current_relearns().items()
        ]

    @property
    def findings(self) -> list[dict[str, Any]]:
        """The anomalies waiting to be acknowledged, newest first."""
        relearns = self._current_relearns()
        return [
            {
                "finding_id": finding["id"],
                "device": finding.get("clientName") or finding["client"],
                "address": finding["client"],
                "kind": finding["kind"],
                "domain": finding.get("domain"),
                "detail": finding["detail"],
                "started": finding["windowStart"],
                "relearning_until": relearns[finding["client"]][1]
                if finding["kind"] in RELEARNED_KINDS and finding["client"] in relearns
                else None,
            }
            for finding in self.data.anomalies or []
            if not finding.get("informational")
        ][:MAX_FINDINGS]

    def _mute_name(
        self, devices: list[str], groups: list[str], kinds: list[str]
    ) -> str:
        self._require_control()
        if not devices and not groups:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="mute_needs_a_target"
            )
        # Sorted: the order they were given in makes no difference.
        return entry_name(
            "mute",
            *(f"device {d.lower()}" for d in sorted(devices, key=str.lower)),
            *(f"group {g}" for g in sorted(groups)),
            *sorted(kinds),
        )

    def _require_control(self) -> None:
        if not self.allow_control:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="control_not_allowed"
            )

    async def async_set_rule(
        self,
        *,
        action: str,
        domain: str,
        group: str | None,
        device: str | None,
        duration: timedelta | None,
        note: str | None,
    ) -> None:
        """Allow or block a domain for everyone, one group or one device."""
        rule: dict[str, Any] = {
            "action": action,
            "domain": domain,
            "note": note or "Made from Home Assistant",
        }
        if device:
            rule["devices"] = [device]
        elif group is not None:
            rule["groups"] = [group]
        if duration:
            # Whole minutes, rounded up.
            rule["forMinutes"] = -int(-duration.total_seconds() // 60)
        name = _rule_name(domain, group, device)
        await self.async_change(self.client.set_rule(name, rule))

    async def async_remove_rule(
        self, domain: str, group: str | None, device: str | None
    ) -> None:
        """Remove the rule for this domain that was made here."""
        name = _rule_name(domain, group, device)
        await self.async_change(self.client.delete_rule(name))

    async def async_start_drill(
        self, node_id: str, seconds: int, group: str | None = None
    ) -> None:
        """Start a drill, and look again as soon as it is over."""
        await self.async_change(self.client.start_drill(node_id, seconds, group))

        async def look(_now: datetime) -> None:
            await self.async_request_refresh()

        self.config_entry.async_on_unload(
            async_call_later(self.hass, seconds + 1, look)
        )

    async def async_change(self, request: Awaitable[Any]) -> None:
        """Make a change, then read the result."""
        try:
            await request
        except TelltaleAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise _change_failed(err) from err
        except TelltaleError as err:
            raise _change_failed(err) from err
        self._slow_due = None
        await self.async_refresh()


def _rule_name(domain: str, group: str | None, device: str | None) -> str:
    """One rule for each domain and whom it is for, whether it allows or blocks."""
    if device:
        scope = f"device {device.lower()}"
    else:
        scope = "everyone" if group is None else f"group {group}"
    return entry_name("rule", scope, domain)


def _is_drill(window: dict[str, Any]) -> bool:
    return (window.get("reason") or "").startswith(DRILL_REASON)


def _change_failed(err: TelltaleError) -> HomeAssistantError:
    if isinstance(err, TelltaleIncompleteError):
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="change_incomplete",
            translation_placeholders={"error": str(err)},
        )
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="change_failed",
        translation_placeholders={"error": str(err)},
    )


def _by(
    items: list[dict[str, Any]] | None, key: str
) -> dict[str, dict[str, Any]] | None:
    """Index items by one of their fields."""
    return None if items is None else {item[key]: item for item in items}


def is_installing(update: dict[str, Any]) -> bool:
    """Whether a node is installing a version, or about to."""
    return bool(update.get("pending")) or (
        (update.get("last") or {}).get("state") == "installing"
    )
