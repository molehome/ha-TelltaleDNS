"""Fixtures for the TelltaleDNS tests."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.telltaledns.const import DOMAIN

from .fake import URL_A, URL_B, FakeTelltale

type Setup = Callable[..., Awaitable[MockConfigEntry]]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations in every test."""
    return


@pytest.fixture
def fake(aioclient_mock: AiohttpClientMocker) -> FakeTelltale:
    """A two-node cluster."""
    return FakeTelltale(aioclient_mock)


@pytest.fixture
def setup(hass: HomeAssistant, fake: FakeTelltale) -> Setup:
    """Return a function that sets the integration up."""

    async def run(*, backup: bool = False, **options: Any) -> MockConfigEntry:
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="TelltaleDNS",
            unique_id="c1",
            data={
                "url": URL_A,
                "token": "tt_1_secret",
                "verify_ssl": True,
                **({"backup_url": URL_B} if backup else {}),
            },
            options=options,
        )
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return run
