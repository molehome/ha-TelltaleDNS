"""TelltaleDNS: DNS health, statistics and per-group controls."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.event import DOMAIN as EVENT_DOMAIN
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    service,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

from .api import TelltaleClient
from .const import (
    CONF_BACKUP_URL,
    CONTROL_PLATFORMS,
    DOMAIN,
    MAX_DRILL_SECONDS,
    MAX_EXPIRY,
    MAX_NOTE,
    MAX_PAUSE_MINUTES,
    MIN_DRILL_SECONDS,
    MUTABLE_KINDS,
    READ_PLATFORMS,
    TOP_LISTS,
)
from .coordinator import TelltaleConfigEntry, TelltaleCoordinator, relearn_store
from .entity import current_device_ids

TEXT = vol.All(cv.string, vol.Strip, vol.Length(min=1))
TEXTS = vol.All(cv.ensure_list, [TEXT])
NOTE = vol.All(cv.string, vol.Length(min=1, max=MAX_NOTE))
EXPIRY = vol.All(
    cv.positive_time_period, vol.Range(min=timedelta(minutes=1), max=MAX_EXPIRY)
)


def _domain(value: str) -> str:
    """Write a domain one way, so that its rule can be found again."""
    return value.lower().rstrip(".")


DOMAIN_NAME = vol.All(TEXT, _domain, vol.Length(min=1))

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "pause_blocking",
        entity_domain=SWITCH_DOMAIN,
        schema={
            vol.Required("duration"): vol.All(
                cv.positive_time_period,
                vol.Range(
                    min=timedelta(minutes=1), max=timedelta(minutes=MAX_PAUSE_MINUTES)
                ),
            )
        },
        func="async_pause_blocking",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "start_maintenance",
        entity_domain=SWITCH_DOMAIN,
        schema={
            vol.Optional("duration"): vol.All(
                cv.positive_time_period,
                vol.Range(min=timedelta(minutes=1), max=timedelta(days=1)),
            ),
            vol.Optional("reason"): vol.All(cv.string, vol.Length(min=1, max=200)),
        },
        func="async_start_maintenance",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "start_drill",
        entity_domain=SWITCH_DOMAIN,
        schema={
            vol.Optional("duration"): vol.All(
                cv.positive_time_period,
                vol.Range(
                    min=timedelta(seconds=MIN_DRILL_SECONDS),
                    max=timedelta(seconds=MAX_DRILL_SECONDS),
                ),
            ),
            vol.Optional("group"): vol.All(cv.string, vol.Length(min=1)),
        },
        func="async_start_drill",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "acknowledge_anomalies",
        entity_domain=EVENT_DOMAIN,
        schema={
            vol.Optional("finding_id"): vol.All(
                cv.ensure_list, [vol.All(cv.string, vol.Length(min=1))]
            ),
            vol.Optional("note"): vol.All(cv.string, vol.Length(min=1, max=200)),
        },
        func="async_acknowledge_anomalies",
    )
    for action in ("allow_domain", "block_domain"):
        service.async_register_platform_entity_service(
            hass,
            DOMAIN,
            action,
            entity_domain=SWITCH_DOMAIN,
            schema={
                vol.Required("domain"): DOMAIN_NAME,
                vol.Optional("device"): TEXT,
                vol.Optional("duration"): EXPIRY,
                vol.Optional("note"): NOTE,
            },
            func=f"async_{action}",
        )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "remove_domain_rule",
        entity_domain=SWITCH_DOMAIN,
        schema={vol.Required("domain"): DOMAIN_NAME, vol.Optional("device"): TEXT},
        func="async_remove_domain_rule",
    )
    whose_anomalies = {
        vol.Required("kind"): vol.All(
            cv.ensure_list, vol.Length(min=1), [vol.In(MUTABLE_KINDS)]
        ),
        vol.Optional("device"): TEXTS,
        vol.Optional("group"): TEXTS,
    }
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "mute_anomalies",
        entity_domain=EVENT_DOMAIN,
        schema={
            **whose_anomalies,
            vol.Optional("duration"): EXPIRY,
            vol.Optional("note"): NOTE,
        },
        func="async_mute_anomalies",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "unmute_anomalies",
        entity_domain=EVENT_DOMAIN,
        schema=whose_anomalies,
        func="async_unmute_anomalies",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "relearn_device",
        entity_domain=EVENT_DOMAIN,
        schema={vol.Required("device"): TEXT, vol.Optional("note"): NOTE},
        func="async_relearn_device",
    )
    return True


def _platforms(allow_control: bool) -> list[Platform]:
    return [*READ_PLATFORMS, *(CONTROL_PLATFORMS if allow_control else [])]


async def async_setup_entry(hass: HomeAssistant, entry: TelltaleConfigEntry) -> bool:
    """Set up one TelltaleDNS node or cluster."""
    urls = [entry.data[CONF_URL]]
    if backup := entry.data.get(CONF_BACKUP_URL):
        urls.append(backup)
    client = TelltaleClient(
        async_get_clientsession(hass, verify_ssl=entry.data[CONF_VERIFY_SSL]),
        urls,
        entry.data[CONF_TOKEN],
    )
    coordinator = TelltaleCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    registry = dr.async_get(hass)
    # Groups and nodes hang off this device, so it has to exist first.
    coordinator.device_id = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="TelltaleDNS",
        entry_type=dr.DeviceEntryType.SERVICE,
    ).id

    @callback
    def update_versions() -> None:
        """Keep the devices' versions current after an upgrade."""
        data = coordinator.data
        versions = {entry.entry_id: data.info.get("version")} | {
            f"{entry.entry_id}_node_{node_id}": node.get("version")
            for node_id, node in data.nodes.items()
        }
        for identifier, version in versions.items():
            device = registry.async_get_device_by_identifier(
                (DOMAIN, identifier), entry.entry_id
            )
            if device and version and device.sw_version != version:
                registry.async_update_device(device.id, sw_version=version)

    entry.async_on_unload(coordinator.async_add_listener(update_versions))

    _remove_other_mode(hass, entry, coordinator.allow_control)
    if not coordinator.top_lists:
        _remove_top_lists(hass, entry)
    await hass.config_entries.async_forward_entry_setups(
        entry, _platforms(coordinator.allow_control)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TelltaleConfigEntry) -> bool:
    """Unload an entry."""
    return await hass.config_entries.async_unload_platforms(
        entry, _platforms(entry.runtime_data.allow_control)
    )


async def async_remove_entry(hass: HomeAssistant, entry: TelltaleConfigEntry) -> None:
    """Forget which devices were relearned."""
    await relearn_store(hass, entry.entry_id).async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: TelltaleConfigEntry, device: DeviceEntry
) -> bool:
    """Let the user delete a group or node that no longer exists."""
    return not device.identifiers & current_device_ids(entry.runtime_data)


def _remove_other_mode(
    hass: HomeAssistant, entry: TelltaleConfigEntry, allow_control: bool
) -> None:
    """Tidy up after switching between read-only and control.

    Blocking is a switch with control and a binary sensor without.
    """
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            item.unique_id.endswith("_blocking_state")
            if allow_control
            else item.domain in CONTROL_PLATFORMS
        ):
            registry.async_remove(item.entity_id)


def _remove_top_lists(hass: HomeAssistant, entry: TelltaleConfigEntry) -> None:
    """Tidy up after the top lists are turned off."""
    registry = er.async_get(hass)
    for kind in TOP_LISTS:
        if entity_id := registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, f"{entry.entry_id}_top_{kind}"
        ):
            registry.async_remove(entity_id)
