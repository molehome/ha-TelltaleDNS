"""What Home Assistant shows, and what happens when TelltaleDNS is in trouble."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from .fake import NODE_A, NODE_B, URL_A, URL_B, finding, upstream


async def tick(hass: HomeAssistant, freezer, seconds: int = 31) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def value(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state, f"{entity_id} isn't in {sorted(hass.states.async_entity_ids())}"
    return state.state


async def test_read_only(hass: HomeAssistant, fake, setup) -> None:
    await setup()
    assert value(hass, "sensor.telltaledns_health") == "healthy"
    assert value(hass, "sensor.telltaledns_queries_24_hours") == "1000"
    assert value(hass, "sensor.telltaledns_blocked_share_24_hours") == "25.0"
    assert value(hass, "sensor.telltaledns_upstream_latency") == "15.0"
    assert value(hass, "sensor.telltaledns_blocking_paused_until") == "unknown"
    assert value(hass, "binary_sensor.telltaledns_blocking") == "on"
    assert value(hass, "binary_sensor.group_kids_blocking") == "on"
    assert value(hass, "binary_sensor.node_alpha_serving_dns") == "on"
    update = hass.states.get("update.node_beta_update")
    assert update.state == "on"
    assert update.attributes["supported_features"] == 0
    # Nothing that changes anything, and nothing was changed.
    for domain in ("switch", "select", "button", "notify"):
        assert not hass.states.async_entity_ids(domain)
    assert not fake.writes()


async def test_never_reads_the_query_log(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    assert not [c for c in fake.calls if "queries" in c[1]]


async def test_health_and_nodes(hass: HomeAssistant, fake, setup, freezer) -> None:
    await setup()
    fake.nodes[NODE_B]["up"] = False
    fake.health = {
        "level": "degraded",
        "reasons": [{"code": "node_down", "node": "beta", "summary": "beta is down"}],
        "missingNodes": ["beta"],
    }
    await tick(hass, freezer)
    health = hass.states.get("sensor.telltaledns_health")
    assert health.state == "degraded"
    assert health.attributes["reasons"] == ["beta is down"]
    assert health.attributes["nodes_not_answering"] == ["beta"]
    beta = hass.states.get("binary_sensor.node_beta_serving_dns")
    assert (beta.state, beta.attributes["reasons"]) == ("off", ["beta is down"])
    assert (
        hass.states.get("binary_sensor.node_alpha_serving_dns").attributes["reasons"]
        == []
    )
    assert value(hass, "sensor.node_beta_query_rate") == STATE_UNAVAILABLE


async def test_backup_node(hass: HomeAssistant, fake, setup, freezer) -> None:
    entry = await setup(backup=True)
    fake.down = {URL_A}
    fake.nodes[NODE_A]["up"] = False
    await tick(hass, freezer)
    assert value(hass, "binary_sensor.node_alpha_serving_dns") == "off"
    assert entry.runtime_data.client.active_url == URL_B
    # The first node is used again once it's back.
    fake.down = set()
    await tick(hass, freezer, 601)
    assert entry.runtime_data.client.active_url == URL_A


async def test_unreachable_and_back(hass: HomeAssistant, fake, setup, freezer) -> None:
    await setup()
    fake.down = {URL_A}
    await tick(hass, freezer)
    assert value(hass, "sensor.telltaledns_health") == STATE_UNAVAILABLE
    fake.down = set()
    await tick(hass, freezer)
    assert value(hass, "sensor.telltaledns_health") == "healthy"


async def test_retry_at_start(hass: HomeAssistant, fake, setup) -> None:
    fake.down = {URL_A}
    entry = await setup()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_statistics_only_token(hass: HomeAssistant, fake, setup) -> None:
    """A token without config:read still gives statistics and health."""
    fake.forbidden = {"/groups", "/lists", "/services", "/config/entries"}
    fake.forbidden |= {"/upstreams", "/alerts"}
    entry = await setup(allow_control=True, services=["tiktok"])
    assert entry.state is ConfigEntryState.LOADED
    assert value(hass, "sensor.telltaledns_health") == "healthy"
    assert not [e for e in hass.states.async_entity_ids() if "group_" in e]
    assert hass.states.get("sensor.telltaledns_active_alerts") is None


async def test_older_version(hass: HomeAssistant, fake, setup) -> None:
    fake.missing = {"/analytics/anomalies", "/blocking", f"/nodes/{NODE_A}/update"}
    entry = await setup(allow_control=True)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("switch.telltaledns_blocking") is None
    assert hass.states.get("event.telltaledns_device_anomaly") is None


async def test_standalone(hass: HomeAssistant, fake, setup) -> None:
    fake.cluster = False
    entry = await setup(allow_control=True)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert {d.name for d in devices} == {"TelltaleDNS", "Group kids", "Group default"}
    assert value(hass, "update.telltaledns_update") == "on"
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.telltaledns_maintenance"},
        blocking=True,
    )
    assert value(hass, "switch.telltaledns_maintenance") == "on"


async def test_anomaly_events(hass: HomeAssistant, fake, setup, freezer) -> None:
    await setup()
    event = "event.telltaledns_device_anomaly"
    # What was there at the start isn't news.
    assert value(hass, event) == "unknown"
    seen = []

    @callback  # in the event loop, so that the order is the order of firing
    def remember(change: Event) -> None:
        if change.data["entity_id"] == event:
            seen.append(change.data["new_state"].attributes)

    hass.bus.async_listen("state_changed", remember)
    fake.anomalies = [
        finding("c", informational=True),
        finding("b", kind="brand_new_kind", clientName=None),
        finding("a"),
        *fake.anomalies,
    ]
    await tick(hass, freezer)
    await tick(hass, freezer)
    fired = list(dict.fromkeys((a["event_type"], a["device"]) for a in seen))
    assert fired == [("beacon", "garden-camera"), ("other", "10.1.1.50")]
    assert seen[0]["domain"] == "example.net"
    assert value(hass, "sensor.telltaledns_unacknowledged_anomalies") == "3"


async def test_repeated_anomalies(hass: HomeAssistant, fake, setup, freezer) -> None:
    """Something that goes on is a repeat until a day has passed."""

    def at(ident: str, start: str, **extra) -> dict:
        extra = {"client": "10.1.1.7", "kind": "rate_spike", "domain": None} | extra
        return finding(ident, windowStart=f"2026-12-{start}:00:00Z", **extra)

    # It was already going on when Home Assistant started.
    fake.anomalies = [at("start", "21T10")]
    await setup()
    for item, repeat in (
        (at("next hour", "21T11"), True),
        (at("another device", "21T11", client="10.1.1.8"), False),
        (at("another kind", "21T11", kind="dga"), False),
        (at("a domain", "21T11", kind="drift", domain="a.example"), False),
        (at("another domain", "21T12", kind="drift", domain="b.example"), False),
        # Repeats don't put off the daily reminder.
        (at("almost a day", "22T09"), True),
        (at("a day", "22T10"), False),
        (at("after the reminder", "22T11"), True),
    ):
        # Acknowledged findings leave the list; that doesn't make the next one new.
        fake.anomalies = [item]
        await tick(hass, freezer)
        found = hass.states.get("event.telltaledns_device_anomaly").attributes
        assert (found["finding_id"], found["repeat"]) == (item["id"], repeat)


async def test_new_and_removed_group(hass: HomeAssistant, fake, setup, freezer) -> None:
    entry = await setup()
    groups = fake.definitions["group"]
    groups["guest"] = {"name": "guest"}
    del groups["kids"]
    await tick(hass, freezer)
    assert value(hass, "binary_sensor.group_guest_blocking") == "on"
    assert value(hass, "binary_sensor.group_kids_blocking") == STATE_UNAVAILABLE

    from custom_components.telltaledns import async_remove_config_entry_device

    registry = dr.async_get(hass)
    for name, removable in (("kids", True), ("guest", False)):
        device = registry.async_get_device_by_identifier(
            ("telltaledns", f"{entry.entry_id}_group_{name}"), entry.entry_id
        )
        assert await async_remove_config_entry_device(hass, entry, device) is removable


def node_device_names(hass: HomeAssistant, entry) -> dict[str, str]:
    """Device names by node ID."""
    prefix = f"{entry.entry_id}_node_"
    return {
        identifier.removeprefix(prefix): device.name
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
        for _, identifier in device.identifiers
        if identifier.startswith(prefix)
    }


@pytest.mark.parametrize(
    ("backup", "host_names", "expected"),
    [
        # Its own name, which only a node with a known address can tell.
        (True, ("one", "two"), ("Node one", "Node two")),
        (False, ("one", "two"), ("Node one", "Node alpha bbbbbb")),
        # A container's ID says nothing: use the address.
        (True, ("0123456789ab", "two"), ("Node 10.1.1.1", "Node two")),
        # The same name twice doesn't tell them apart.
        (True, ("pi", "pi"), ("Node alpha aaaaaa", "Node alpha bbbbbb")),
    ],
)
async def test_nodes_sharing_a_site(
    hass: HomeAssistant, fake, setup, *, backup, host_names, expected
) -> None:
    fake.nodes[NODE_B]["site"] = "alpha"
    fake.host_names = dict(zip((URL_A, URL_B), host_names, strict=True))
    entry = await setup(backup=backup)
    assert node_device_names(hass, entry) == dict(
        zip((NODE_A, NODE_B), expected, strict=True)
    )


async def test_node_down_at_start_keeps_its_name(
    hass: HomeAssistant, fake, setup
) -> None:
    fake.nodes[NODE_B]["site"] = "alpha"
    entry = await setup(backup=True)
    fake.down.add(URL_B)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert node_device_names(hass, entry) == {NODE_A: "Node one", NODE_B: "Node two"}


async def test_shared_site_blames_the_right_node(
    hass: HomeAssistant, fake, setup
) -> None:
    fake.nodes[NODE_B] |= {"site": "alpha", "up": False}
    fake.health = {
        "level": "degraded",
        "reasons": [{"code": "node_down", "node": "alpha", "summary": "unreachable"}],
    }
    await setup(backup=True)
    one = hass.states.get("binary_sensor.node_one_serving_dns")
    two = hass.states.get("binary_sensor.node_two_serving_dns")
    assert (one.state, one.attributes["reasons"]) == ("on", [])
    assert (two.state, two.attributes["reasons"]) == ("off", ["unreachable"])


async def test_version_after_upgrade(hass: HomeAssistant, fake, setup, freezer) -> None:
    entry = await setup()
    fake.nodes[NODE_B]["version"] = "0.16.0"
    await tick(hass, freezer)
    device = dr.async_get(hass).async_get_device_by_identifier(
        ("telltaledns", f"{entry.entry_id}_node_{NODE_B}"), entry.entry_id
    )
    assert device.sw_version == "0.16.0"
    assert value(hass, "update.node_beta_update") == "off"


async def test_top_lists(hass: HomeAssistant, fake, setup, freezer) -> None:
    entry = await setup()
    devices = "sensor.telltaledns_top_devices_24_hours"
    blocked = "sensor.telltaledns_top_blocked_domains_24_hours"
    assert hass.states.get(devices) is None
    # Not even read unless wanted.
    assert not [c for c in fake.calls if c[1] == "/stats/top"]

    hass.config_entries.async_update_entry(entry, options={"top_lists": True})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert value(hass, devices) == "90"
    assert hass.states.get(devices).attributes["top"] == [
        {"name": "garden-camera", "queries": 90},
        {"name": "10.1.1.51", "queries": 10},
    ]
    assert value(hass, "sensor.telltaledns_top_domains_24_hours") == "60"
    assert value(hass, blocked) == "0"
    entity = hass.data["entity_components"]["sensor"].get_entity(devices)
    assert "top" in entity._state_info["unrecorded_attributes"]

    # They're extra: a token that can't read them breaks nothing else.
    fake.forbidden = {"/stats/top"}
    await tick(hass, freezer, 660)
    assert value(hass, devices) == STATE_UNAVAILABLE
    assert value(hass, "sensor.telltaledns_health") == "healthy"

    hass.config_entries.async_update_entry(entry, options={})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(devices) is None


async def test_private_details_stay_out_of_history(
    hass: HomeAssistant, fake, setup
) -> None:
    await setup()
    entity = hass.data["entity_components"]["event"].get_entity(
        "event.telltaledns_device_anomaly"
    )
    unrecorded = entity._state_info["unrecorded_attributes"]
    assert {"device", "address", "domain", "detail"} <= unrecorded
    entity = hass.data["entity_components"]["sensor"].get_entity(
        "sensor.telltaledns_active_alerts"
    )
    assert "alerts" in entity._state_info["unrecorded_attributes"]
    entity = hass.data["entity_components"]["sensor"].get_entity(
        "sensor.telltaledns_unacknowledged_anomalies"
    )
    unrecorded = entity._state_info["unrecorded_attributes"]
    assert {"findings", "relearning"} <= unrecorded


async def test_diagnostics(hass: HomeAssistant, hass_client, fake, setup) -> None:
    entry = await setup(backup=True)
    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert result["groups"] == 2
    assert result["anomalies"] == {"beacon": 1}
    assert result["upstreams"] == {"closed": 1, "open": 1}
    for secret in ("tt_1", "10.1.1", "example", "garden", "kids", "quad9", "c1"):
        assert secret not in str(result)


async def test_unload_and_switch_mode(hass: HomeAssistant, fake, setup) -> None:
    entry = await setup(allow_control=True)
    registry = er.async_get(hass)
    assert registry.async_get("switch.telltaledns_blocking")
    hass.config_entries.async_update_entry(entry, options={"allow_control": False})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get("switch.telltaledns_blocking") is None
    assert value(hass, "binary_sensor.telltaledns_blocking") == "on"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_upstreams(hass: HomeAssistant, fake, setup, freezer) -> None:
    await setup()
    well, latency = (
        "binary_sensor.telltaledns_upstream_quad9",
        "sensor.telltaledns_upstream_quad9_latency",
    )
    assert (value(hass, well), value(hass, latency)) == ("on", "12.34")
    # Set aside, and never answered: there is no time to show.
    assert value(hass, "binary_sensor.telltaledns_upstream_spare") == "off"
    assert value(hass, "sensor.telltaledns_upstream_spare_latency") == "unknown"
    # An address can hold an account's ID.
    assert "account-1234" not in str([s.as_dict() for s in hass.states.async_all()])
    fake.upstreams[0]["breaker"] = "half_open"
    fake.upstreams[1:] = [upstream("new")]
    await tick(hass, freezer)
    assert value(hass, well) == "off"
    assert value(hass, "binary_sensor.telltaledns_upstream_spare") == "unavailable"
    assert value(hass, "binary_sensor.telltaledns_upstream_new") == "on"


async def test_alerts(hass: HomeAssistant, fake, setup, freezer) -> None:
    await setup(backup=True)
    alerts = "sensor.telltaledns_active_alerts"
    assert value(hass, alerts) == "0"
    alert = {"rule": "upstream-down", "subject": "quad9", "summary": "quad9 is down"}
    fake.firing = [alert]
    await tick(hass, freezer)
    assert value(hass, alerts) == "1"
    assert hass.states.get(alerts).attributes["alerts"] == [alert]
    # The second address is the primary now: ask it.
    fake.primary = URL_B
    await tick(hass, freezer)
    assert value(hass, alerts) == "1"
    # Nobody who checks the rules can be reached: not the same as no alerts.
    fake.primary = "http://10.1.1.3:8053"
    await tick(hass, freezer)
    assert value(hass, alerts) == "unknown"
    assert value(hass, "sensor.telltaledns_health") == "healthy"
