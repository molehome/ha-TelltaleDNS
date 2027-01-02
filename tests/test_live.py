"""The integration against real TelltaleDNS nodes, checked with real DNS queries.

Skipped unless TELLTALE_BIN names a `telltale` binary. It starts a two-node cluster on
127.0.0.1 in a temporary folder and touches nothing else:

    TELLTALE_BIN=./telltale-x86_64-linux python -m pytest tests/test_live.py
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import threading
import time
from typing import Any, ClassVar
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_socket import enable_socket

from custom_components.telltaledns.const import DOMAIN, MUTABLE_KINDS

from .test_control import call, enable
from .test_read import value

BINARY = os.environ.get("TELLTALE_BIN")
pytestmark = pytest.mark.skipif(not BINARY, reason="TELLTALE_BIN isn't set")

UPSTREAM = 15399
WEB = 15398
REAL = b"\x5d\xb8\xd8\x22"
BLOCKED = b"\0\0\0\0"
KID, OTHER = "127.0.0.2", "127.0.0.1"

SHARED = f"""
[[upstream]]
name = "fake"
url = "udp://127.0.0.1:{UPSTREAM}"
[[upstream_group]]
name = "default"
members = ["fake"]
"""
FIRST = """
[[list]]
name = "ads"
rules = ["||ads.example.com^"]
[[list]]
name = "web"
url = "http://127.0.0.1:15398/list.txt"
[[group]]
name = "kids"
priority = 10
networks = ["127.0.0.2/32"]
"""


class WebList(BaseHTTPRequestHandler):
    """A filter list on the web."""

    names: ClassVar[list[str]] = ["first.example.net"]

    def do_GET(self) -> None:
        """Send the list as it is now."""
        body = "".join(f"||{name}^\n" for name in self.names).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        """Keep quiet."""


class Node:
    """One TelltaleDNS process."""

    def __init__(self, folder: Path, site: str, offset: int, extra: str = "") -> None:
        """Write its configuration."""
        self.data = folder / site
        self.data.mkdir()
        self.config = folder / f"{site}.toml"
        self.dns = 15300 + offset
        self.cluster_port = 18440 + offset
        self.url = f"http://127.0.0.1:{18050 + offset}"
        self.process: subprocess.Popen | None = None
        self.config.write_text(
            f'config_version = 1\n[node]\ndata_dir = "{self.data}"\n'
            f'[api]\nlisten = "127.0.0.1:{18050 + offset}"\n'
            f'[cluster]\nsite = "{site}"\nlisten = "127.0.0.1:{self.cluster_port}"\n'
            f'[telemetry.metrics]\nlisten = "127.0.0.1:{19150 + offset}"\n'
            f'[[listen]]\nproto = "udp"\naddr = "127.0.0.1:{self.dns}"\n'
            f"{SHARED}{extra}"
        )

    def run(self, *args: str) -> str:
        """Run a `telltale` command for this node."""
        return subprocess.run(
            [BINARY, *args, "--config", str(self.config)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def start(self) -> None:
        """Start serving."""
        log = (self.data / "log").open("a")
        self.process = subprocess.Popen(
            [BINARY, "run", "--config", str(self.config)], stdout=log, stderr=log
        )
        for _ in range(100):
            try:
                build_opener().open(f"{self.url}/readyz", timeout=1).close()
            except URLError, OSError:
                time.sleep(0.2)
            else:
                return
        pytest.fail((self.data / "log").read_text()[-2000:])

    def stop(self) -> None:
        """Stop, as if the machine died."""
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process = None


def serve_upstream(sock: socket.socket) -> None:
    """Answer every A query with the same address."""
    while True:
        try:
            query, client = sock.recvfrom(4096)
        except OSError:
            return
        end = 12
        while query[end]:
            end += query[end] + 1
        end += 5
        answer = b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4" + REAL
        # `*.nosuch.org` doesn't exist; everything else does.
        if b"\x06nosuch\x03org\0" in query:
            sock.sendto(query[:2] + b"\x81\x83\0\1" + b"\0" * 6 + query[12:end], client)
            continue
        is_a = query[end - 4 : end - 2] == b"\0\1"
        sock.sendto(
            query[:2]
            + b"\x81\x80\0\1"
            + (b"\0\1" if is_a else b"\0\0")
            + b"\0\0\0\0"
            + query[12:end]
            + (answer if is_a else b""),
            client,
        )


def lookup(node: Node, name: str, source: str) -> bytes:
    """Ask a node for a name's address, as a device at `source`."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((source, 0))
        sock.settimeout(3)
        labels = b"".join(bytes([len(p)]) + p.encode() for p in name.split("."))
        sock.sendto(
            secrets.token_bytes(2) + b"\1\0\0\1\0\0\0\0\0\0" + labels + b"\0\0\1\0\1",
            ("127.0.0.1", node.dns),
        )
        return sock.recv(4096)[-4:]


@pytest.fixture(scope="module")
def cluster(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[tuple[Node, Node, dict[str, str]]]:
    """Two nodes, and tokens made as a person would."""
    enable_socket()  # the harness turns sockets off; only 127.0.0.1 is allowed
    folder = tmp_path_factory.mktemp("telltale")
    upstream = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    upstream.bind(("127.0.0.1", UPSTREAM))
    threading.Thread(target=serve_upstream, args=(upstream,), daemon=True).start()
    web = ThreadingHTTPServer(("127.0.0.1", WEB), WebList)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    first, second = Node(folder, "alpha", 1, FIRST), Node(folder, "beta", 2)
    try:
        first.run(
            *("cluster", "init", "--name", "test", "--site", "alpha"),
            *("--advertise", f"https://127.0.0.1:{first.cluster_port}"),
        )
        first.start()
        opener = build_opener(HTTPCookieProcessor(CookieJar()))

        def post(path: str, body: dict[str, Any], csrf: str = "") -> dict[str, Any]:
            request = Request(
                f"{first.url}/api/v1{path}",
                json.dumps(body).encode(),
                {"Content-Type": "application/json", "X-CSRF-Token": csrf},
            )
            return json.loads(opener.open(request).read())

        session = post(
            "/auth/setup",
            {
                "setupToken": (first.data / "setup-token").read_text().strip(),
                "username": "test",
                "password": secrets.token_hex(12),
            },
        )
        chosen = {"kind": "agent", "ratePerMinute": 1000}
        read = ["analytics:read", "config:read"]
        change = ["ops:pause", "ops:maintenance", "ops:anomalies", "ops:drill"]
        change += ["config:write:groups", "config:write:lists"]
        change += ["config:write:rules", "config:write:anomalies"]
        change += ["ops:cache", "ops:annotate"]
        tokens = {
            name: post("/tokens", {"name": name, **body}, session["csrfToken"])["token"]
            for name, body in {
                "read": {**chosen, "scopes": read},
                "chosen": {**chosen, "scopes": [*read, *change]},
                "write": {"scope": "write"},
            }.items()
        }
        join = first.run("cluster", "token", "create", "--ttl", "1h")
        token = re.search(r"tt_join_\S+", join)
        assert token
        second.run("cluster", "join", token[0], "--site", "beta")
        second.start()
        time.sleep(4)  # the first sync
        yield first, second, tokens
    finally:
        second.stop()
        first.stop()
        upstream.close()
        web.shutdown()
        web.server_close()


async def connect(
    hass: HomeAssistant, cluster: Any, token: str, *, control: bool = True
):
    """Set up through the user interface's own steps."""
    first, second, tokens = cluster
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {
            "url": first.url,
            "backup_url": second.url,
            "token": tokens[token],
            "verify_ssl": True,
            "allow_control": control,
        },
    )
    assert "errors" not in result or not result["errors"], result
    entry = result["result"]
    if control:
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, "services": ["tiktok"]}
        )
        await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def becomes(node: Node, name: str, source: str, expected: bytes) -> None:
    """Wait for an answer: rules are compiled in the background."""
    loop = asyncio.get_running_loop()
    answer = b""
    for _ in range(40):
        answer = await loop.run_in_executor(None, lookup, node, name, source)
        if answer == expected:
            return
        await asyncio.sleep(0.25)
    pytest.fail(f"{name} for {source} is {answer!r}, not {expected!r}")


async def test_read_only(hass: HomeAssistant, socket_enabled, cluster) -> None:
    for _ in range(3):
        lookup(cluster[0], "example.org", OTHER)
    entry = await connect(hass, cluster, "read", control=False)
    assert value(hass, "sensor.telltaledns_health") in ("healthy", "degraded")
    assert float(value(hass, "sensor.telltaledns_queries_24_hours")) >= 3
    for site in ("alpha", "beta"):
        assert value(hass, f"binary_sensor.node_{site}_serving_dns") == "on"
    assert not hass.states.async_entity_ids("switch")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_read_token_cannot_control(
    hass: HomeAssistant, socket_enabled, cluster
) -> None:
    with pytest.raises(AssertionError, match="read_only_token"):
        await connect(hass, cluster, "read")


@pytest.mark.parametrize("token", ["chosen", "write"])
async def test_control(
    hass: HomeAssistant, socket_enabled, cluster, token: str
) -> None:
    """Every kind of change, seen by devices on both nodes."""
    first, second, _ = cluster
    entry = await connect(hass, cluster, token)
    kids = "switch.group_kids_blocking"

    for node in (first, second):
        await becomes(node, "ads.example.com", KID, BLOCKED)

    # One group's pause leaves everyone else filtered.
    await call(hass, "switch.turn_off", kids)
    assert value(hass, kids) == "off"
    for node in (first, second):
        await becomes(node, "ads.example.com", KID, REAL)
        await becomes(node, "ads.example.com", OTHER, BLOCKED)
    await call(hass, "switch.turn_on", kids)
    await becomes(second, "ads.example.com", KID, BLOCKED)

    main = "switch.telltaledns_blocking"
    await call(hass, "telltaledns.pause_blocking", main, duration={"minutes": 5})
    assert value(hass, main) == value(hass, kids) == "off"
    await becomes(second, "ads.example.com", OTHER, REAL)
    await call(hass, "switch.turn_on", main)
    await becomes(second, "ads.example.com", OTHER, BLOCKED)

    # A blocked service, for one group. Its networks must survive the change.
    service = "switch.group_kids_block_tiktok"
    await call(hass, "switch.turn_on", service)
    assert value(hass, service) == "on"
    for node in (first, second):
        await becomes(node, "tiktok.com", KID, BLOCKED)
        await becomes(node, "tiktok.com", OTHER, REAL)
    await call(hass, "switch.turn_off", service)
    await becomes(second, "tiktok.com", KID, REAL)

    safe = "switch.group_kids_safe_search"
    youtube = "select.group_kids_youtube_restriction"
    await call(hass, "switch.turn_on", safe)
    assert value(hass, youtube) == "strict"
    for option in ("moderate", "off", "strict"):
        await call(hass, "select.select_option", youtube, option=option)
        assert value(hass, youtube) == option
    await call(hass, "switch.turn_off", safe)
    assert value(hass, safe) == "off"

    # `default` isn't in the configuration file.
    await call(hass, "switch.turn_on", "switch.group_default_block_tiktok")
    await becomes(second, "tiktok.com", OTHER, BLOCKED)
    await becomes(second, "tiktok.com", KID, REAL)
    await call(hass, "switch.turn_off", "switch.group_default_block_tiktok")

    ads = "switch.telltaledns_filter_list_ads"
    await call(hass, "switch.turn_off", ads)
    await becomes(second, "ads.example.com", OTHER, REAL)
    await call(hass, "switch.turn_on", ads)
    await becomes(second, "ads.example.com", OTHER, BLOCKED)

    maintenance = "switch.node_beta_maintenance"
    await call(
        hass, "telltaledns.start_maintenance", maintenance, duration={"minutes": 10}
    )
    assert value(hass, maintenance) == "on"
    await call(hass, "switch.turn_off", maintenance)
    assert value(hass, maintenance) == "off"
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("token", ["chosen", "write"])
async def test_domain_rules(
    hass: HomeAssistant, socket_enabled, cluster, token: str
) -> None:
    """Rules decide before the lists, for whoever they are about, on both nodes."""
    first, second, _ = cluster
    entry = await connect(hass, cluster, token)
    main, kids = "switch.telltaledns_blocking", "switch.group_kids_blocking"
    allow, block, remove = (
        f"telltaledns.{n}"
        for n in ("allow_domain", "block_domain", "remove_domain_rule")
    )
    ads = {"domain": "ads.example.com"}
    await call(hass, allow, kids, **ads, duration={"minutes": 30}, note="A test")
    for node in (first, second):
        await becomes(node, "ads.example.com", KID, REAL)
        await becomes(node, "ads.example.com", OTHER, BLOCKED)
    # Blocking it for the same group replaces that rule.
    await call(hass, block, kids, **ads)
    await becomes(second, "ads.example.com", KID, BLOCKED)
    await call(hass, allow, main, **ads)
    await becomes(second, "ads.example.com", OTHER, REAL)
    await becomes(second, "ads.example.com", KID, BLOCKED)
    # A device's rule wins from its group's.
    await call(hass, allow, main, **ads, device=KID)
    await becomes(second, "ads.example.com", KID, REAL)
    for switch, whose in ((kids, {}), (main, {}), (main, {"device": KID})):
        await call(hass, remove, switch, **ads, **whose)
    for source in (KID, OTHER):
        await becomes(second, "ads.example.com", source, BLOCKED)
    with pytest.raises(HomeAssistantError, match="didn't make the change"):
        await call(hass, remove, main, **ads)
    with pytest.raises(HomeAssistantError, match="didn't make the change"):
        await call(hass, allow, main, domain="not a domain")

    await becomes(second, "sub.other.example.com", OTHER, REAL)
    await call(hass, block, main, domain="other.example.com")
    await becomes(second, "sub.other.example.com", OTHER, BLOCKED)
    await call(hass, remove, main, domain="other.example.com")
    await becomes(second, "sub.other.example.com", OTHER, REAL)
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("token", ["chosen", "write"])
async def test_mute_flush_and_note(
    hass: HomeAssistant, socket_enabled, cluster, token: str
) -> None:
    """TelltaleDNS takes each of them, and has it afterwards."""
    first = cluster[0]
    entry = await connect(hass, cluster, token)
    client = entry.runtime_data.client
    event = "event.telltaledns_device_anomaly"

    async def mutes() -> list[dict[str, Any]]:
        items = await client._items("/config/entries", kind="anomaly_mute")
        return [i["definition"] for i in items if i.get("definition")]

    whose = {"kind": list(MUTABLE_KINDS), "device": [KID], "group": ["kids"]}
    mute, unmute = "telltaledns.mute_anomalies", "telltaledns.unmute_anomalies"
    await call(hass, mute, event, **whose, duration={"days": 7}, note="A test")
    (made,) = await mutes()
    assert made["devices"] == [KID]
    assert made["groups"] == ["kids"]
    assert set(made["kinds"]) == set(MUTABLE_KINDS)
    assert made["expires"]
    await call(hass, unmute, event, **whose)
    assert await mutes() == []

    lookup(first, "cached.example.org", OTHER)
    looked = await client._get("/cache/lookup", name="cached.example.org")
    assert "cached.example.org" in json.dumps(looked)
    await call(hass, "button.press", "button.telltaledns_flush_cache")
    result = await client._request("POST", "/cache/flush", body={})
    assert result["totalRemoved"] == 0

    text = f"Router restarted, {token}"
    note = "notify.telltaledns_chart_note"
    await call(hass, "notify.send_message", note, message=text)
    notes = await client._items("/annotations")
    assert text in {n.get("text") or n.get("summary") for n in notes}
    await hass.config_entries.async_remove(entry.entry_id)


@pytest.mark.parametrize("token", ["chosen", "write"])
async def test_relearn_device(
    hass: HomeAssistant, socket_enabled, cluster, token: str
) -> None:
    """Both nodes answer, though a cluster this young has learned nothing yet."""
    entry = await connect(hass, cluster, token)
    client = entry.runtime_data.client
    result = await client._request(
        "POST",
        "/analytics/anomalies/relearn",
        params={"dryRun": "true"},
        body={"client": KID},
    )
    assert len(result["nodes"]) == 2
    assert not [n for n in result["nodes"] if n.get("error") or n.get("warning")]
    action, event = "telltaledns.relearn_device", "event.telltaledns_device_anomaly"
    with pytest.raises(HomeAssistantError, match="nothing to relearn"):
        await call(hass, action, event, device=KID, note="A test")
    with pytest.raises(HomeAssistantError, match="nobody-knows-me"):
        await call(hass, action, event, device="nobody-knows-me")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_own_service(hass: HomeAssistant, socket_enabled, cluster) -> None:
    """A service of one's own: blocked, renamed and deleted."""
    second = cluster[1]
    entry = await connect(hass, cluster, "write")
    client = entry.runtime_data.client

    async def write(method: str, name: str | None = None) -> None:
        body = name and {"name": name, "rules": ["||games.example.net^"]}
        await client._request(method, "/services/games", body=body)
        entry.runtime_data._slow_due = None
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    await write("PUT", "Games")
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "services": ["games"]}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    client = entry.runtime_data.client
    switch = "switch.group_kids_block_games"
    await call(hass, "switch.turn_on", switch)
    await becomes(second, "games.example.net", KID, BLOCKED)
    await becomes(second, "games.example.net", OTHER, REAL)
    await write("PUT", "Online games")
    name = hass.states.get(switch).attributes["friendly_name"]
    assert name.endswith("Block Online games")
    await call(hass, "switch.turn_off", switch)
    await becomes(second, "games.example.net", KID, REAL)
    await write("DELETE")
    assert hass.states.get(switch) is None
    await hass.config_entries.async_remove(entry.entry_id)


async def test_upstreams_and_alerts(
    hass: HomeAssistant, socket_enabled, cluster
) -> None:
    """Whichever node is asked: here the replica comes first."""
    first, second, tokens = cluster
    lookup(second, "upstream.example.org", OTHER)
    turned = (second, first, tokens)
    entry = await connect(hass, turned, "read", control=False)
    assert value(hass, "binary_sensor.telltaledns_upstream_fake") == "on"
    assert float(value(hass, "sensor.telltaledns_upstream_fake_latency")) >= 0
    assert value(hass, "sensor.telltaledns_active_alerts").isdigit()
    await hass.config_entries.async_remove(entry.entry_id)


async def test_refresh_lists(hass: HomeAssistant, socket_enabled, cluster) -> None:
    """The button downloads a list that changed on the web."""
    second = cluster[1]
    entry = await connect(hass, cluster, "write")
    button = "button.telltaledns_refresh_filter_lists"
    await becomes(second, "first.example.net", OTHER, BLOCKED)
    await becomes(second, "second.example.net", OTHER, REAL)
    WebList.names.append("second.example.net")
    await call(hass, "button.press", button)
    await becomes(second, "second.example.net", OTHER, BLOCKED)
    # TelltaleDNS allows one refresh of a list every 10 seconds, and says so.
    with pytest.raises(HomeAssistantError, match="TelltaleDNS didn't make the change"):
        await call(hass, "button.press", button)
    await hass.config_entries.async_remove(entry.entry_id)


async def test_refresh_needs_a_role(
    hass: HomeAssistant, socket_enabled, cluster
) -> None:
    entry = await connect(hass, cluster, "chosen")
    with pytest.raises(HomeAssistantError, match="agent tokens can't use"):
        await call(hass, "button.press", "button.telltaledns_refresh_filter_lists")
    await hass.config_entries.async_remove(entry.entry_id)


async def test_anomaly(hass: HomeAssistant, socket_enabled, cluster) -> None:
    """A real finding: a device asks for many names that don't exist."""
    first = cluster[0]
    entry = await connect(hass, cluster, "chosen")
    event = "event.telltaledns_device_anomaly"
    count = "sensor.telltaledns_unacknowledged_anomalies"
    assert value(hass, event) == "unknown"
    for number in range(90):
        lookup(first, f"name{number}.nosuch.org", KID)
    for _ in range(100):
        await entry.runtime_data.async_refresh()
        if value(hass, event) != "unknown":
            break
        # A minute is judged once the device asks something in a later one.
        lookup(first, "example.org", KID)
        await asyncio.sleep(2)
    found = hass.states.get(event).attributes
    assert found["event_type"] == "nxdomain_storm"
    assert found["address"].startswith(KID)
    assert found["detail"]
    assert value(hass, count) == "1"
    (waiting,) = hass.states.get(count).attributes["findings"]
    assert waiting["finding_id"] == found["finding_id"]
    assert waiting["kind"] == "nxdomain_storm"
    await call(
        hass,
        "telltaledns.acknowledge_anomalies",
        event,
        finding_id=found["finding_id"],
        note="A test",
    )
    for _ in range(20):
        await entry.runtime_data.async_refresh()
        if value(hass, count) == "0":
            break
        await asyncio.sleep(0.5)
    assert value(hass, count) == "0"
    await hass.config_entries.async_remove(entry.entry_id)


async def test_top_lists(hass: HomeAssistant, socket_enabled, cluster) -> None:
    for _ in range(5):
        lookup(cluster[0], "busy.example.org", OTHER)
    entry = await connect(hass, cluster, "read", control=False)
    hass.config_entries.async_update_entry(entry, options={"top_lists": True})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    top = {
        kind: hass.states.get(f"sensor.telltaledns_top_{kind}_24_hours").attributes[
            "top"
        ]
        for kind in ("devices", "domains", "blocked_domains")
    }
    assert OTHER in {i["name"] for i in top["devices"]}
    assert "busy.example.org" in {i["name"] for i in top["domains"]}
    assert "ads.example.com" in {i["name"] for i in top["blocked_domains"]}
    assert "busy.example.org" not in {i["name"] for i in top["blocked_domains"]}
    await hass.config_entries.async_remove(entry.entry_id)


async def test_drill(hass: HomeAssistant, socket_enabled, cluster) -> None:
    """The node goes silent, the other one answers, and it comes back."""
    first, second, _ = cluster
    entry = await connect(hass, cluster, "chosen")
    drill = "switch.node_alpha_failover_drill"
    # The node is never silent for itself, and devices are known once they've asked.
    await becomes(first, "example.org", KID, REAL)
    await enable(hass, drill)
    await call(hass, "telltaledns.start_drill", drill, duration={"seconds": 60})
    assert value(hass, drill) == "on"
    assert value(hass, "switch.node_alpha_maintenance") == "off"
    loop = asyncio.get_running_loop()
    with pytest.raises(TimeoutError):
        await loop.run_in_executor(None, lookup, first, "example.org", KID)
    await becomes(second, "example.org", KID, REAL)
    await call(hass, "switch.turn_off", drill)
    assert value(hass, drill) == "off"
    await becomes(first, "example.org", KID, REAL)
    with pytest.raises(HomeAssistantError, match="10 minutes between drills"):
        await call(hass, "switch.turn_on", drill)
    await hass.config_entries.async_remove(entry.entry_id)


async def test_first_node_dies(hass: HomeAssistant, socket_enabled, cluster) -> None:
    """The second node still reports, and reports the first as down."""
    first, _second, _ = cluster
    entry = await connect(hass, cluster, "read", control=False)
    first.stop()
    try:
        for _ in range(60):
            await entry.runtime_data.async_refresh()
            if value(hass, "binary_sensor.node_alpha_serving_dns") == "off":
                break
            await asyncio.sleep(0.5)
        assert value(hass, "binary_sensor.node_alpha_serving_dns") == "off"
        assert value(hass, "binary_sensor.node_beta_serving_dns") == "on"
        assert value(hass, "sensor.telltaledns_health") != "healthy"
        assert hass.states.get("sensor.telltaledns_health").attributes["reasons"]
    finally:
        await asyncio.get_running_loop().run_in_executor(None, first.start)
    await hass.config_entries.async_remove(entry.entry_id)
