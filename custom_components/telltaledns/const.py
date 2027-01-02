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
CONF_TOP_LISTS: Final = "top_lists"

DEFAULT_PORT: Final = 8053
# API tokens with chosen permissions may pause for at most an hour.
DEFAULT_PAUSE_MINUTES: Final = 60
MAX_PAUSE_MINUTES: Final = 1440

# TelltaleDNS's own limits: a drill that runs longer is an outage.
MIN_DRILL_SECONDS: Final = 15
MAX_DRILL_SECONDS: Final = 300
DEFAULT_DRILL_SECONDS: Final = 60

TOP_LISTS: Final = ["clients", "domains", "blocked"]
TOP_LENGTH: Final = 10

SCAN_INTERVAL: Final = timedelta(seconds=30)
# Lists, versions and update state change rarely.
SLOW_INTERVAL: Final = timedelta(minutes=10)

READ_PLATFORMS: Final = [
    Platform.BINARY_SENSOR,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.UPDATE,
]
CONTROL_PLATFORMS: Final = [
    Platform.BUTTON,
    Platform.NOTIFY,
    Platform.SELECT,
    Platform.SWITCH,
]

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
# What TelltaleDNS can mute. `chatty_loop` is only informational, so it has no event.
MUTABLE_KINDS: Final = [k for k in ANOMALY_KINDS if k != "other"] + ["chatty_loop"]

# What a relearn resets, and so keeps quiet for a while.
RELEARNED_KINDS: Final = ["rate_spike", "domain_volume", "drift"]
# TelltaleDNS's own time until an hour of the day is judged again, if it doesn't say.
RELEARN_HOURS: Final = 72
STORAGE_VERSION: Final = 1
# The newest findings are enough to act on, and keep the state small.
MAX_FINDINGS: Final = 50

# A rule or mute that expires later than this might as well be permanent.
MAX_EXPIRY: Final = timedelta(days=366)
MAX_NOTE: Final = 200
