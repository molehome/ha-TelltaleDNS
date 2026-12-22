"""The blueprints, run in Home Assistant as a user would have them."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import shutil
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
)

from .fake import PUSH_URL, URL_A, finding
from .test_control import call
from .test_read import tick, value

SOURCE = Path(__file__).parents[1] / "blueprints"
EVENT = "event.telltaledns_device_anomaly"
HEALTH = "sensor.telltaledns_health"


@pytest.fixture(autouse=True)
def blueprints(hass: HomeAssistant, tmp_path: Path, monkeypatch) -> None:
    """Install the blueprints in an empty configuration folder."""
    shutil.copytree(SOURCE, tmp_path / "blueprints")
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))


async def use(hass: HomeAssistant, domain: str, path: str, **inputs: Any) -> None:
    """Create an automation or script from a blueprint."""
    item = {"use_blueprint": {"path": f"telltaledns/{path}.yaml", "input": inputs}}
    if domain == "automation":
        config: Any = {"id": "test", "alias": "Test", **item}
    else:
        config = {"test": {"alias": "Test", **item}}
    assert await async_setup_component(hass, domain, {domain: config})
    await hass.async_block_till_done()
    assert hass.states.get(f"{domain}.test").state != "unavailable"


@pytest.fixture
async def phone(hass: HomeAssistant, fake, hass_client) -> str:
    """A registered phone; returns its device ID."""
    assert await async_setup_component(hass, "notify", {})
    assert await async_setup_component(hass, "mobile_app", {})
    await hass.async_block_till_done(wait_background_tasks=True)
    client = await hass_client()
    response = await client.post(
        "/api/mobile_app/registrations",
        json={
            "app_data": {"push_token": "x", "push_url": f"{PUSH_URL}/send"},
            "app_id": "io.example",
            "app_name": "Test",
            "app_version": "1",
            "device_id": "phone",
            "device_name": "Phone",
            "manufacturer": "Test",
            "model": "Test",
            "os_name": "Test",
            "os_version": "1",
            "supports_encryption": False,
        },
    )
    assert response.status == 201, await response.text()
    await hass.async_block_till_done()
    return next(iter(hass.data["mobile_app"]["devices"].values())).id


async def test_anomaly_with_button(
    hass: HomeAssistant, fake, setup, freezer, phone: str
) -> None:
    await setup(allow_control=True)
    await use(
        hass,
        "automation",
        "device_anomaly",
        anomaly=EVENT,
        phone=phone,
        acknowledge=True,
        kinds=["beacon"],
    )
    # Both arrive in one reading; only one is of a chosen kind.
    fake.anomalies = [
        finding("new", domain="new.example"),
        finding("other", kind="dga"),
        finding("old"),
    ]
    await tick(hass, freezer)
    assert len(fake.pushes) == 1
    push = fake.pushes[0]
    assert push["title"] == "Unusual: garden-camera"
    assert "every 60 seconds" in push["message"]
    button = push["data"]["actions"][0]

    # Someone else's button does nothing.
    hass.bus.async_fire("mobile_app_notification_action", {"action": "OPEN_GARAGE"})
    await hass.async_block_till_done()
    assert not fake.writes()

    hass.bus.async_fire("mobile_app_notification_action", {"action": button["action"]})
    await hass.async_block_till_done()
    assert fake.writes()[-1][2] == {"ids": ["new"]}
    assert value(hass, "sensor.telltaledns_unacknowledged_anomalies") == "2"


async def test_anomaly_without_button(
    hass: HomeAssistant, fake, setup, freezer, phone: str
) -> None:
    await setup()
    await use(hass, "automation", "device_anomaly", anomaly=EVENT, phone=phone)
    fake.anomalies = [
        finding("b", domain="new.example"),
        finding("a", kind="never_seen"),
        finding("old"),
    ]
    await tick(hass, freezer)
    assert len(fake.pushes) == 2
    assert fake.pushes[0]["data"]["actions"] == []
    # An outage doesn't repeat the last one.
    fake.down = {URL_A}
    await tick(hass, freezer)
    fake.down = set()
    await tick(hass, freezer)
    assert len(fake.pushes) == 2


@pytest.mark.parametrize(("inputs", "pushes"), [({}, 1), ({"repeats": True}, 3)])
async def test_anomaly_repeats(
    hass: HomeAssistant, fake, setup, freezer, phone: str, *, inputs, pushes: int
) -> None:
    """Something that goes on for hours is told once, unless asked for."""
    await setup()
    await use(
        hass, "automation", "device_anomaly", anomaly=EVENT, phone=phone, **inputs
    )
    for hour in (11, 12, 13):
        start = f"2026-12-21T{hour}:00:00Z"
        spike = finding(str(hour), kind="rate_spike", domain=None, windowStart=start)
        fake.anomalies = [spike, *fake.anomalies]
        await tick(hass, freezer)
    assert len(fake.pushes) == pushes


async def test_health(hass: HomeAssistant, fake, setup, freezer) -> None:
    await setup()
    sent = async_mock_service(hass, "notify", "send_message")
    await use(
        hass,
        "automation",
        "dns_health",
        health=HEALTH,
        notify_target={"entity_id": "notify.phone"},
    )

    async def pass_time(minutes: int) -> None:
        for _ in range(minutes * 2):
            freezer.tick(timedelta(seconds=31))
            async_fire_time_changed(hass)
            await hass.async_block_till_done(wait_background_tasks=True)

    bad = {"level": "degraded", "reasons": [{"code": "x", "summary": "beta is down"}]}
    good = fake.health

    # A blip: nothing, not even that it's over.
    fake.health = bad
    await pass_time(2)
    fake.health = good
    await pass_time(7)
    assert not sent

    fake.health = bad
    await pass_time(7)
    assert [(c.data["title"], c.data["message"]) for c in sent] == [
        ("DNS needs a look", "beta is down")
    ]
    fake.health = good
    await pass_time(7)
    assert sent[-1].data["title"] == "DNS is healthy again"
    fake.down = {URL_A}
    await pass_time(7)
    assert sent[-1].data["title"] == "Can't reach TelltaleDNS"
    assert len(sent) == 3


async def test_pause_script(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    await use(hass, "script", "pause_blocking", blocking="switch.group_kids_blocking")
    await hass.services.async_call("script", "test", blocking=True)
    assert fake.writes()[-1][2] == {"minutes": 10, "group": "kids"}
    assert value(hass, "switch.group_kids_blocking") == "off"


async def test_acknowledge_all(hass: HomeAssistant, fake, setup) -> None:
    await setup(allow_control=True)
    await call(
        hass, "telltaledns.acknowledge_anomalies", EVENT, finding_id="x", note="why"
    )
    assert fake.writes()[-1][2] == {"ids": ["x"], "note": "why"}
    await call(hass, "button.press", "button.telltaledns_acknowledge_anomalies")
    assert fake.writes()[-1][2] == {"ids": ["old"]}
    assert value(hass, "sensor.telltaledns_unacknowledged_anomalies") == "0"
    # Nothing left: nothing to send.
    count = len(fake.writes())
    await call(hass, "button.press", "button.telltaledns_acknowledge_anomalies")
    assert len(fake.writes()) == count


async def test_acknowledge_needs_control(hass: HomeAssistant, fake, setup) -> None:
    await setup()
    with pytest.raises(ServiceValidationError):
        await call(hass, "telltaledns.acknowledge_anomalies", EVENT)
    assert not fake.writes()
