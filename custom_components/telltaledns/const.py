"""Constants for the TelltaleDNS integration."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "telltaledns"
LOGGER = logging.getLogger(__package__)

CONF_BACKUP_URL: Final = "backup_url"
CONF_ALLOW_CONTROL: Final = "allow_control"
CONF_PAUSE_MINUTES: Final = "pause_minutes"
CONF_SERVICES: Final = "services"

DEFAULT_PORT: Final = 8053
# API tokens with chosen permissions may pause for at most an hour.
DEFAULT_PAUSE_MINUTES: Final = 60
MAX_PAUSE_MINUTES: Final = 1440

SCAN_INTERVAL: Final = timedelta(seconds=30)
# Lists, versions and update state change rarely.
SLOW_INTERVAL: Final = timedelta(minutes=10)

READ_PLATFORMS: Final = [
    Platform.BINARY_SENSOR,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.UPDATE,
]
CONTROL_PLATFORMS: Final = [Platform.BUTTON, Platform.SELECT, Platform.SWITCH]

ANOMALY_KINDS: Final = [
    "rate_spike",
    "domain_volume",
    "drift",
    "beacon",
    "nxdomain_storm",
    "dga",
    "reverse_sweep",
    "other",
]
