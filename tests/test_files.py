"""Texts, icons and code agree."""

from __future__ import annotations

import json
from pathlib import Path
import re

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import yaml

from custom_components.telltaledns import (
    button,
    const,
    event,
    select,
    sensor,
    switch,
    update,
)

ROOT = Path(const.__file__).parent


def test_every_entity_has_a_name_and_icon(hass) -> None:
    names = json.loads((ROOT / "translations/en.json").read_text())["entity"]
    icons = json.loads((ROOT / "icons.json").read_text())["entity"]
    used = {d.key for d in (*sensor.SENSORS, sensor.ANOMALIES, sensor.PAUSED_UNTIL)}
    used |= {f"top_{kind}" for kind in const.TOP_LISTS}
    used |= {f"group_{d.key}" for d in sensor.GROUP_SENSORS}
    used |= {f"node_{d.key}" for d in sensor.NODE_SENSORS}
    assert set(names["sensor"]) == used
    assert set(icons["sensor"]) == used
    for platform in ("switch", "binary_sensor", "button", "event", "select"):
        assert set(icons[platform]) == set(names[platform])
    states = names["event"]["anomaly"]["state_attributes"]["event_type"]["state"]
    assert set(states) == set(const.ANOMALY_KINDS)
    assert all((button, event, select, switch, update))


def test_errors_are_translated() -> None:
    texts = json.loads((ROOT / "translations/en.json").read_text())
    code = "".join(p.read_text() for p in ROOT.glob("*.py"))
    keys = set(re.findall(r'translation_key="(\w+)"', code)) - {"group", "node"}
    assert keys == set(texts["exceptions"])


async def test_readme_examples_are_valid(hass: HomeAssistant) -> None:
    readme = (ROOT.parents[1] / "README.md").read_text()
    examples = [
        yaml.safe_load(b) for b in re.findall(r"```yaml\n(.*?)```", readme, re.S)
    ]
    automations = [e for e in examples if "triggers" in e]
    scripts = {f"example_{i}": e for i, e in enumerate(examples) if "sequence" in e}
    assert (len(automations), len(scripts)) == (1, 0)
    assert await async_setup_component(hass, "automation", {"automation": automations})
    assert await async_setup_component(hass, "script", {"script": scripts})
    states = hass.states.async_all(("automation", "script"))
    assert [s.state for s in states if s.state == "unavailable"] == []
    assert len(states) == 1
    # Stops the clock triggers.
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "all"}, blocking=True
    )
