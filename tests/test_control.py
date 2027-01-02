"""Changes: only what was asked for, and never at the cost of other settings."""

from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest

from .fake import NODE_B, URL_A, finding
from .test_read import tick, value


async def call(hass: HomeAssistant, action: str, entity_id: str, **data: Any) -> None:
    domain, name = action.split(".")
    await hass.services.async_call(
        domain, name, {"entity_id": entity_id, **data}, blocking=True
    )


MAIN = "switch.telltaledns_blocking"
KIDS = "switch.group_kids_blocking"


async def test_pause_everyone(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    await call(hass, "switch.turn_off", MAIN)
    assert fake.writes()[-1] == ("POST", "/blocking/pause", {"minutes": 60})
    assert value(hass, MAIN) == "off"
    assert value(hass, KIDS) == "off"
    assert value(hass, "sensor.telltaledns_blocking_paused_until") != "unknown"
    # Ending one group's pause wouldn't help while everyone is paused.
    with pytest.raises(ServiceValidationError):
        await call(hass, "switch.turn_on", KIDS)
    await call(hass, "switch.turn_on", MAIN)
    assert value(hass, MAIN) == value(hass, KIDS) == "on"


async def test_pause_one_group(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True, pause_minutes=15)
    await call(hass, "switch.turn_off", KIDS)
    assert fake.writes()[-1][2] == {"minutes": 15, "group": "kids"}
    assert (value(hass, MAIN), value(hass, KIDS)) == ("on", "off")
    assert value(hass, "switch.group_default_blocking") == "on"
    await call(hass, "switch.turn_on", KIDS)
    assert fake.writes()[-1][2] == {"group": "kids"}
    assert value(hass, KIDS) == "on"


async def test_pause_action(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    pause = "telltaledns.pause_blocking"
    await call(hass, pause, KIDS, duration={"minutes": 9, "seconds": 30})
    assert fake.writes()[-1][2] == {"minutes": 10, "group": "kids"}
    with pytest.raises(Exception, match="value must be at most"):
        await call(hass, pause, KIDS, duration={"hours": 25})
    with pytest.raises(ServiceValidationError):
        await call(hass, pause, "switch.group_kids_safe_search", duration={"hours": 1})


async def test_group_settings_keep_the_rest(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True, services=["tiktok"])
    before = deepcopy(fake.definitions["group"]["kids"])
    await call(hass, "switch.turn_on", "switch.group_kids_safe_search")
    assert value(hass, "switch.group_kids_safe_search") == "on"
    await call(
        hass,
        "select.select_option",
        "select.group_kids_youtube_restriction",
        option="moderate",
    )
    await call(hass, "switch.turn_on", "switch.group_kids_block_tiktok")
    assert fake.definitions["group"]["kids"] == {
        **before,
        "safe_search": True,
        "youtube_restrict": "moderate",
        "blocked_services": ["roblox", "tiktok"],
    }
    await call(hass, "switch.turn_off", "switch.group_kids_block_tiktok")
    assert fake.definitions["group"]["kids"]["blocked_services"] == ["roblox"]


async def test_default_group_is_created(hass: HomeAssistant, fake, setup) -> None:
    """It exists without being configured, and must stay the last resort."""
    await setup(allow_control=True)
    await call(hass, "switch.turn_on", "switch.group_default_safe_search")
    assert fake.definitions["group"]["default"] == {
        "name": "default",
        "priority": -2147483648,
        "safe_search": True,
    }


async def test_change_made_elsewhere_survives(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    kids = fake.definitions["group"]["kids"]
    fake.meanwhile = lambda: kids.update(schedules=["bedtime", "homework"])
    await call(hass, "switch.turn_on", "switch.group_kids_safe_search")
    assert fake.definitions["group"]["kids"]["safe_search"] is True
    assert fake.definitions["group"]["kids"]["schedules"] == ["bedtime", "homework"]


async def test_list(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    before = deepcopy(fake.definitions["list"]["ads"])
    await call(hass, "switch.turn_off", "switch.telltaledns_filter_list_ads")
    assert fake.definitions["list"]["ads"] == {**before, "enabled": False}
    assert value(hass, "switch.telltaledns_filter_list_ads") == "off"


async def test_refresh_lists(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    button = "button.telltaledns_refresh_filter_lists"
    await call(hass, "button.press", button)
    # `mine` is written by hand: there is nothing to download.
    assert [w[1] for w in fake.writes()] == ["/lists/ads/refresh"]
    fake.refresh_ok = False
    with pytest.raises(HomeAssistantError, match="ads: timed out"):
        await call(hass, "button.press", button)


async def test_maintenance(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    switch = "switch.node_beta_maintenance"
    await call(
        hass,
        "telltaledns.start_maintenance",
        switch,
        duration={"minutes": 30},
        reason="SD card swap",
    )
    assert fake.writes()[-1] == (
        "POST",
        f"/nodes/{NODE_B}/maintenance",
        {"forSecs": 1800, "reason": "SD card swap"},
    )
    assert hass.states.get(switch).attributes["reason"] == "SD card swap"
    assert value(hass, "switch.node_alpha_maintenance") == "off"
    await call(hass, "switch.turn_off", switch)
    assert value(hass, switch) == "off"


async def enable(hass: HomeAssistant, entity_id: str) -> None:
    """Turn on an entity that is off by default."""
    registry = er.async_get(hass)
    entry = registry.async_update_entity(entity_id, disabled_by=None)
    assert await hass.config_entries.async_reload(entry.config_entry_id)
    await hass.async_block_till_done()


async def test_drill(hass: HomeAssistant, fake, setup, freezer) -> None:
    await setup(allow_control=True)
    drill, maintenance = (
        "switch.node_beta_failover_drill",
        "switch.node_beta_maintenance",
    )
    assert hass.states.get(drill) is None
    await enable(hass, drill)
    assert value(hass, drill) == "off"
    everyone = {
        "forSecs": 60,
        "targets": "all",
        "reason": "Started from Home Assistant",
        "handover": False,
    }
    await call(hass, "switch.turn_on", drill)
    assert fake.writes()[-1] == ("POST", f"/nodes/{NODE_B}/drill", everyone)
    # TelltaleDNS reports a drill as a kind of maintenance; here it's one or the other.
    assert (value(hass, drill), value(hass, maintenance)) == ("on", "off")
    await call(hass, "switch.turn_off", drill)
    assert fake.writes()[-1][:2] == ("DELETE", f"/nodes/{NODE_B}/drill")
    assert value(hass, drill) == "off"

    action = "telltaledns.start_drill"
    await call(hass, action, drill, duration={"seconds": 20}, group="kids")
    assert fake.writes()[-1][2] == everyone | {
        "forSecs": 20,
        "targets": {"group": "kids"},
    }
    # It ends by itself, and shows without waiting for the next reading.
    fake.maintenance.clear()
    await tick(hass, freezer, 22)
    assert value(hass, drill) == "off"

    for seconds in (14, 301):
        with pytest.raises(Exception, match="value must be at"):
            await call(hass, action, drill, duration={"seconds": seconds})
    with pytest.raises(ServiceValidationError):
        await call(hass, action, maintenance)


async def test_no_drill_without_another_node(hass: HomeAssistant, fake, setup) -> None:
    del fake.nodes[NODE_B]
    await setup(allow_control=True)
    assert not [e for e in er.async_get(hass).entities if e.endswith("_drill")]


async def test_install_update(hass: HomeAssistant, fake, setup) -> None:
    fake.role = "admin"
    fake.install = {"install": "native", "enabled": True}
    await setup(allow_control=True)
    await call(hass, "update.install", "update.node_beta_update")
    assert fake.writes()[-1][1:] == (f"/nodes/{NODE_B}/update", {"to": "0.16.0"})
    assert hass.states.get("update.node_beta_update").attributes["in_progress"]


async def test_no_install_for_operator(hass: HomeAssistant, fake, setup) -> None:
    fake.install = {"install": "native", "enabled": True}
    await setup(allow_control=True)
    state = hass.states.get("update.node_beta_update")
    assert state.attributes["supported_features"] == 0


async def test_refused_change(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    fake.forbidden = {"/blocking/pause"}
    with pytest.raises(HomeAssistantError, match=r"operator role\. Ask an admin"):
        await call(hass, "switch.turn_off", MAIN)
    assert value(hass, MAIN) == "on"


async def test_change_with_a_revoked_token(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    fake.token_ok = False
    with pytest.raises(HomeAssistantError):
        await call(hass, "switch.turn_off", MAIN)
    await hass.async_block_till_done()
    assert hass.config_entries.flow.async_progress()[0]["step_id"] == "reauth_confirm"


async def test_change_through_the_backup_node(hass: HomeAssistant, fake, setup) -> None:
    await setup(backup=True, allow_control=True)
    fake.down = {URL_A}
    await call(hass, "switch.turn_off", MAIN)
    assert len(fake.writes()) == 1
    assert value(hass, MAIN) == "off"


async def test_uncertain_change_is_not_repeated(
    hass: HomeAssistant, fake, setup, monkeypatch
) -> None:
    """After a timeout the change may have been made: don't send it again."""
    await setup(backup=True, allow_control=True)

    def slow(*args: Any) -> None:
        raise TimeoutError

    monkeypatch.setattr(fake, "post", slow)
    with pytest.raises(HomeAssistantError, match="TimeoutError"):
        await call(hass, "switch.turn_off", MAIN)
    assert len(fake.writes()) == 1


async def test_domain_rules(hass: HomeAssistant, fake, setup) -> None:
    """Everyone, one group or one device; the same choice replaces its own rule."""
    await setup(allow_control=True)
    allow, block, remove = (
        f"telltaledns.{n}"
        for n in ("allow_domain", "block_domain", "remove_domain_rule")
    )
    await call(hass, allow, MAIN, domain="Shop.Example.com.")
    (everyone,) = fake.rules.values()
    assert everyone == {
        "action": "allow",
        "domain": "shop.example.com",
        "note": "Made from Home Assistant",
    }
    await call(
        hass,
        block,
        KIDS,
        domain="game.example.com",
        duration={"minutes": 29, "seconds": 5},
        note="Homework",
    )
    assert list(fake.rules.values())[1] == {
        "action": "block",
        "domain": "game.example.com",
        "groups": ["kids"],
        "forMinutes": 30,
        "note": "Homework",
    }
    await call(hass, block, MAIN, domain="game.example.com", device="10.1.1.50")
    # A device is narrower than its group, whichever switch was chosen.
    assert list(fake.rules.values())[2]["devices"] == ["10.1.1.50"]
    assert "groups" not in list(fake.rules.values())[2]

    await call(hass, block, MAIN, domain="shop.example.com")
    assert [r["action"] for r in fake.rules.values()] == ["block"] * 3
    await call(hass, remove, KIDS, domain="GAME.example.com")
    await call(hass, remove, MAIN, domain="game.example.com", device="10.1.1.50")
    assert [r["domain"] for r in fake.rules.values()] == ["shop.example.com"]
    with pytest.raises(HomeAssistantError, match="no such entry"):
        await call(hass, remove, KIDS, domain="shop.example.com")
    with pytest.raises(ServiceValidationError):
        await call(hass, allow, "switch.group_kids_safe_search", domain="a.example")
    for bad in ({"domain": " . "}, {"domain": "a.example", "duration": {"days": 400}}):
        with pytest.raises(Exception, match=r"length|value must be"):
            await call(hass, allow, MAIN, **bad)


async def test_mute_anomalies(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    event = "event.telltaledns_device_anomaly"
    mute, unmute = "telltaledns.mute_anomalies", "telltaledns.unmute_anomalies"
    await call(
        hass,
        mute,
        event,
        kind=["reverse_sweep", "beacon"],
        device=["10.1.1.50", "nas"],
        duration={"days": 7},
        note="Backups",
    )
    ((name, made),) = fake.mutes.items()
    expires = dt_util.parse_datetime(made.pop("expires"))
    assert abs(expires - dt_util.utcnow() - timedelta(days=7)) < timedelta(minutes=1)
    assert made == {
        "kinds": ["reverse_sweep", "beacon"],
        "devices": ["10.1.1.50", "nas"],
        "note": "Backups",
    }
    # The same mute in another order replaces the first, here without an end.
    same = {"kind": ["beacon", "reverse_sweep"], "device": ["NAS", "10.1.1.50"]}
    await call(hass, mute, event, **same)
    assert list(fake.mutes) == [name]
    assert "expires" not in fake.mutes[name]
    await call(hass, mute, event, kind="dga", group="kids")
    assert list(fake.mutes.values())[1]["groups"] == ["kids"]
    await call(hass, unmute, event, **same)
    assert [m["kinds"] for m in fake.mutes.values()] == [["dga"]]
    with pytest.raises(ServiceValidationError, match="devices or groups"):
        await call(hass, mute, event, kind="dga")
    with pytest.raises(Exception, match="value must be one of"):
        await call(hass, mute, event, kind="other", device="nas")


async def test_mute_needs_control(hass: HomeAssistant, fake, setup) -> None:
    """The event exists without control too."""
    await setup()
    with pytest.raises(ServiceValidationError, match="Let Home Assistant"):
        await call(
            hass,
            "telltaledns.mute_anomalies",
            "event.telltaledns_device_anomaly",
            kind="dga",
            device="nas",
        )
    assert fake.writes() == []


async def test_relearn_device(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    event = "event.telltaledns_device_anomaly"
    relearn = "telltaledns.relearn_device"
    await call(hass, relearn, event, device=" 10.1.1.50 ", note="New backup job")
    await call(hass, relearn, event, device="nas")
    assert fake.relearned == [
        {"client": "10.1.1.50", "note": "New backup job"},
        {"client": "nas"},
    ]
    # A name from the router isn't one TelltaleDNS takes. Its own words say so.
    with pytest.raises(HomeAssistantError, match=r"no such device\. Use its address"):
        await call(hass, relearn, event, device="garden-camera")
    with pytest.raises(Exception, match="length"):
        await call(hass, relearn, event, device=" ")
    fake.has_baselines = False
    with pytest.raises(HomeAssistantError, match="nothing to relearn"):
        await call(hass, relearn, event, device="10.1.1.50")


@pytest.mark.parametrize("field", ["error", "warning"])
async def test_relearn_on_some_nodes_only(
    hass: HomeAssistant, fake, setup, field: str
) -> None:
    """The request succeeds, so each node has to be looked at."""
    await setup(allow_control=True)
    fake.relearn_says = {"beta": {field: "not saved"}}
    with pytest.raises(HomeAssistantError, match=r"Not every .*beta: not saved"):
        await call(
            hass,
            "telltaledns.relearn_device",
            "event.telltaledns_device_anomaly",
            device="10.1.1.50",
        )


async def test_findings_and_relearning(
    hass: HomeAssistant, fake, setup, freezer
) -> None:
    """Each waiting finding, and which devices are learning again."""
    entry = await setup(allow_control=True)
    sensor = "sensor.telltaledns_unacknowledged_anomalies"
    fake.anomalies = [
        finding("spike", kind="rate_spike", domain=None),
        finding("see", kind="chatty_loop", informational=True),
        finding("beacon"),
        finding("other", kind="drift", client="10.1.1.60", clientName=None),
    ]
    await tick(hass, freezer)

    def shown() -> dict[str, str | None]:
        found = hass.states.get(sensor).attributes["findings"]
        return {f["finding_id"]: f["relearning_until"] for f in found}

    assert shown() == {"spike": None, "beacon": None, "other": None}
    assert hass.states.get(sensor).attributes["relearning"] == []
    first = hass.states.get(sensor).attributes["findings"][0]
    assert first["device"] == "garden-camera"
    assert first["address"] == "10.1.1.50"
    assert first["kind"] == "rate_spike"

    event, relearn = "event.telltaledns_device_anomaly", "telltaledns.relearn_device"
    await call(hass, relearn, event, device="10.1.1.50")
    until = (dt_util.utcnow().replace(microsecond=0) + timedelta(hours=72)).isoformat()
    # Only for the kinds that it resets.
    assert shown() == {"spike": until, "beacon": None, "other": None}
    # It did reach one node.
    fake.relearn_says = {"beta": {"error": "unreachable"}}
    with pytest.raises(HomeAssistantError, match="beta: unreachable"):
        await call(hass, relearn, event, device="nas")
    await tick(hass, freezer)
    assert shown()["other"] is not None

    # Kept over a restart, until it is over.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert shown()["spike"] == until
    addresses = [d["address"] for d in hass.states.get(sensor).attributes["relearning"]]
    assert addresses == ["10.1.1.50", "10.1.1.60", "10.1.1.61"]
    await tick(hass, freezer, 73 * 3600)
    assert shown() == {"spike": None, "beacon": None, "other": None}
    assert hass.states.get(sensor).attributes["relearning"] == []


async def test_relearn_that_did_nothing_is_not_kept(
    hass: HomeAssistant, fake, setup
) -> None:
    await setup(allow_control=True)
    fake.has_baselines = False
    with pytest.raises(HomeAssistantError):
        await call(
            hass,
            "telltaledns.relearn_device",
            "event.telltaledns_device_anomaly",
            device="10.1.1.50",
        )
    state = hass.states.get("sensor.telltaledns_unacknowledged_anomalies")
    assert state.attributes["relearning"] == []


async def test_relearn_needs_a_newer_version(hass: HomeAssistant, fake, setup) -> None:
    fake.node_version = "0.14.0"
    await setup(allow_control=True)
    with pytest.raises(HomeAssistantError, match=r"needs TelltaleDNS 0\.15\.0"):
        await call(
            hass,
            "telltaledns.relearn_device",
            "event.telltaledns_device_anomaly",
            device="10.1.1.50",
        )


async def test_relearn_needs_control(hass: HomeAssistant, fake, setup) -> None:
    await setup()
    with pytest.raises(ServiceValidationError, match="Let Home Assistant"):
        await call(
            hass,
            "telltaledns.relearn_device",
            "event.telltaledns_device_anomaly",
            device="10.1.1.50",
        )
    assert fake.writes() == []


async def test_renamed_and_deleted_service(
    hass: HomeAssistant, fake, setup, freezer
) -> None:
    """Services of people's own can change while Home Assistant runs."""
    fake.services["games"] = "Games"
    entry = await setup(allow_control=True, services=["games", "tiktok"])
    switch = "switch.group_kids_block_games"
    registry = er.async_get(hass)
    fake.services["games"] = "Online games"
    await tick(hass, freezer, 601)
    # The name follows; the entity ID, which automations use, doesn't.
    name = "Group kids Block Online games"
    assert hass.states.get(switch).attributes["friendly_name"] == name
    assert registry.async_get(switch).original_name == "Block Online games"

    # An older node, asked while the cluster is upgraded, knows no such services.
    del fake.services["games"]
    fake.node_version = "0.14.0"
    await tick(hass, freezer, 601)
    assert value(hass, switch) == "off"
    fake.node_version = "0.15.0"
    fake.forbidden = {"/services"}
    await tick(hass, freezer, 601)
    assert value(hass, switch) == "off"

    fake.forbidden = set()
    await tick(hass, freezer, 601)
    assert hass.states.get(switch) is None
    assert registry.async_get(switch) is None
    assert registry.async_get("switch.group_default_block_games") is None
    assert value(hass, "switch.group_kids_block_tiktok") == "off"

    fake.services["games"] = "Games"
    await tick(hass, freezer, 601)
    assert value(hass, switch) == "off"
    # Deleted while the integration wasn't running.
    await hass.config_entries.async_unload(entry.entry_id)
    del fake.services["games"]
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(switch) is None


async def test_flush_cache(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    button = "button.telltaledns_flush_cache"
    await call(hass, "button.press", button)
    assert fake.writes() == [("POST", "/cache/flush", {})]
    fake.flush_errors = {"beta": "unreachable"}
    with pytest.raises(HomeAssistantError, match="beta: unreachable"):
        await call(hass, "button.press", button)


async def test_chart_note(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    note = "notify.telltaledns_chart_note"
    await call(hass, "notify.send_message", note, message="Router\n  restarted")
    await call(hass, "notify.send_message", note, message="x" * 300)
    assert fake.notes == ["Router restarted", "x" * 199 + "…"]


async def test_whole_minutes() -> None:
    from custom_components.telltaledns.switch import _minutes

    assert _minutes(timedelta(minutes=1)) == 1
    assert _minutes(timedelta(minutes=1, seconds=1)) == 2
