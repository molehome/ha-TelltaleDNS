"""Setup, new token, changed address and options."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.telltaledns.api import normalise_url
from custom_components.telltaledns.const import DOMAIN

from .fake import URL_A, URL_B

INPUT = {
    "url": "10.1.1.1",
    "token": " tt_1_secret ",
    "verify_ssl": True,
    "allow_control": False,
}


async def start(hass: HomeAssistant, data: dict):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_user(hass: HomeAssistant, fake) -> None:
    result = await start(hass, {**INPUT, "backup_url": URL_B})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        "url": URL_A,
        "backup_url": URL_B,
        "token": "tt_1_secret",
        "verify_ssl": True,
    }
    assert result["options"] == {"allow_control": False}
    assert result["result"].unique_id == "c1"
    assert not fake.writes()


async def test_standalone_id(hass: HomeAssistant, fake) -> None:
    fake.cluster = False
    result = await start(hass, INPUT)
    assert result["result"].unique_id == "10.1.1.1:8053"


async def test_errors_then_success(hass: HomeAssistant, fake) -> None:
    fake.token_ok = False
    result = await start(hass, INPUT)
    assert result["errors"] == {"token": "invalid_auth"}
    flow = result["flow_id"]

    async def again(**changes):
        return await hass.config_entries.flow.async_configure(
            flow, {**INPUT, **changes}
        )

    fake.token_ok = True
    fake.down = {URL_A}
    assert (await again())["errors"] == {"url": "cannot_connect"}
    assert (await again(url="ftp://x"))["errors"] == {"url": "invalid_url"}
    assert (await again(url=" "))["errors"] == {"url": "invalid_url"}
    fake.down = {URL_B}
    assert (await again(backup_url=URL_B))["errors"] == {"backup_url": "cannot_connect"}
    fake.down = set()
    fake.cluster = False
    assert (await again(backup_url=URL_B))["errors"] == {
        "backup_url": "different_cluster"
    }
    fake.forbidden = {"/stats/summary"}
    assert (await again())["errors"] == {"token": "missing_permission"}
    fake.forbidden = set()
    fake.role = "viewer"
    assert (await again(allow_control=True))["errors"] == {
        "allow_control": "read_only_token"
    }
    assert (await again())["type"] is FlowResultType.CREATE_ENTRY


async def test_already_configured(hass: HomeAssistant, setup) -> None:
    await setup()
    result = await start(hass, {**INPUT, "url": URL_B})
    assert result["reason"] == "already_configured"


async def test_reauth(hass: HomeAssistant, fake, setup) -> None:
    fake.token_ok = False
    entry = await setup(backup=True)
    flow = hass.config_entries.flow.async_progress()[0]
    assert flow["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"token": "bad"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    fake.token_ok = True
    fake.down = {URL_B}  # a node that is down mustn't block a new token
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"token": "new"}
    )
    assert result["reason"] == "reauth_successful"
    assert entry.data["token"] == "new"
    assert entry.data["backup_url"] == URL_B


async def test_reconfigure(hass: HomeAssistant, fake, setup) -> None:
    entry = await setup(backup=True)
    result = await entry.start_reconfigure_flow(hass)
    # The stored token never goes back to the browser.
    suggested = {
        str(k): (k.description or {}).get("suggested_value")
        for k in result["data_schema"].schema
    }
    assert suggested["url"] == URL_A
    assert suggested["token"] is None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"url": URL_B, "token": "new", "verify_ssl": True}
    )
    assert result["reason"] == "reconfigure_successful"
    assert dict(entry.data) == {"url": URL_B, "token": "new", "verify_ssl": True}


async def test_options(hass: HomeAssistant, fake, setup) -> None:
    entry = await setup()
    new = {
        "allow_control": True,
        "pause_minutes": 15,
        "services": ["tiktok"],
        "top_lists": True,
    }
    fake.role = "viewer"
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], new)
    assert result["errors"] == {"allow_control": "read_only_token"}
    fake.role = "operator"
    result = await hass.config_entries.options.async_configure(result["flow_id"], new)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get("switch.group_kids_block_tiktok").state == "off"
    assert hass.states.get("sensor.telltaledns_top_domains_24_hours").state == "60"
    assert hass.states.get("binary_sensor.telltaledns_blocking") is None


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("dns.lan", "http://dns.lan:8053"),
        ("10.0.0.1:9000", "http://10.0.0.1:9000"),
        ("https://dns.example.com/", "https://dns.example.com"),
        ("https://example.com/dns/", "https://example.com/dns"),
        ("[fd00::1]", "http://[fd00::1]:8053"),
    ],
)
def test_normalise_url(given: str, expected: str) -> None:
    assert normalise_url(given) == expected


@pytest.mark.parametrize(
    "given", ["", "http://", "http://u:p@host", "http://host/?token=x", "file:///etc"]
)
def test_normalise_url_refused(given: str) -> None:
    with pytest.raises(ValueError):
        normalise_url(given)
