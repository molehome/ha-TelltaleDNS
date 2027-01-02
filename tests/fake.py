"""A stand-in for a TelltaleDNS cluster, with answers shaped like 0.15.0's."""

from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
from http import HTTPStatus
import json
import re
from typing import Any
from unittest.mock import Mock

from aiohttp import ClientConnectorError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)
from yarl import URL

URL_A = "http://10.1.1.1:8053"
URL_B = "http://10.1.1.2:8053"
PUSH_URL = "https://push.example.com"
NODE_A = "aaaaaaaaaaaaaaaa"
NODE_B = "bbbbbbbbbbbbbbbb"


def finding(ident: str, **extra: Any) -> dict[str, Any]:
    """An anomaly finding."""
    return {
        "id": ident,
        "kind": "beacon",
        "client": "10.1.1.50",
        "clientName": "garden-camera",
        "domain": "example.net",
        "windowStart": "2026-12-21T10:00:00Z",
        "windowSeconds": 3600,
        "observed": 60.0,
        "baseline": 1.0,
        "spread": 1.0,
        "threshold": 10.0,
        "detail": "garden-camera asked for example.net every 60 seconds",
        "informational": False,
        **extra,
    }


def upstream(name: str, **extra: Any) -> dict[str, Any]:
    """An upstream server. Its address can hold an account's ID."""
    return {
        "id": 1,
        "name": name,
        "endpoint": f"https://dns.example.com/account-1234/{name}",
        "groups": ["default"],
        "backupGroups": [],
        "breaker": "closed",
        "requests": 100,
        "failures": 1,
        "latencyEwmaMs": 12.34,
        **extra,
    }


class Refused(Exception):
    """An error answer."""

    def __init__(self, status: int, detail: str, hint: str | None = None) -> None:
        """Remember the answer."""
        super().__init__(detail)
        self.status = status
        self.body = {"status": status, "detail": detail, "hint": hint}


class FakeTelltale:
    """Keeps state, so a change shows up in the next read."""

    def __init__(self, mock: AiohttpClientMocker) -> None:
        """Answer for both nodes."""
        self.mock = mock
        self.role = "operator"
        self.token_ok = True
        self.forbidden: set[str] = set()
        self.missing: set[str] = set()
        self.down: set[str] = set()
        # What each node calls itself.
        self.host_names = {URL_A: "one", URL_B: "two"}
        self.origin = ""
        self.cluster = True
        self.version = 7
        # Runs once, just before a write is checked: someone else's change.
        self.meanwhile: Any = None
        self.pushes: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str, Any]] = []
        self.pauses: list[dict[str, Any]] = []
        self.health: dict[str, Any] = {"level": "healthy", "reasons": []}
        self.anomalies: list[dict[str, Any]] = [finding("old")]
        self.install = {"install": "container", "enabled": False}
        self.update: dict[str, Any] = {
            "state": "available",
            "latest": "0.16.0",
            "notesUrl": "https://example.com/notes",
            "how": "Pull the new image.",
        }
        self.maintenance: dict[str, dict[str, Any]] = {}
        self.refresh_ok = True
        self.upstreams: list[dict[str, Any]] = [
            upstream("quad9"),
            upstream("spare", breaker="open", requests=4, failures=4),
        ]
        self.firing: list[dict[str, Any]] = []
        # Only the primary checks the alert rules.
        self.primary = URL_A
        self.rules: dict[str, dict[str, Any]] = {}
        self.mutes: dict[str, dict[str, Any]] = {}
        self.notes: list[str] = []
        self.flush_errors: dict[str, str] = {}
        self.node_version = "0.15.0"
        self.services = {"tiktok": "TikTok", "roblox": "Roblox"}
        # What each node says went wrong with a relearn, and who was relearned.
        self.relearn_says: dict[str, dict[str, str]] = {}
        self.relearned: list[dict[str, Any]] = []
        self.has_baselines = True
        self.top = {
            "clients": [
                {"key": "10.1.1.50", "name": "garden-camera", "count": 90},
                {"key": "10.1.1.51", "count": 10},
            ],
            "domains": [{"key": "example.net", "count": 60}],
            "blocked": [],
        }
        self.definitions: dict[str, dict[str, dict[str, Any]]] = {
            "group": {
                "kids": {
                    "name": "kids",
                    "priority": 10,
                    "networks": ["10.1.2.0/24"],
                    "schedules": ["bedtime"],
                    "blocked_services": ["roblox"],
                },
            },
            "list": {
                "ads": {
                    "name": "ads",
                    "kind": "block",
                    "enabled": True,
                    "url": "https://user:(hidden)@example.com/ads.txt",
                },
                "mine": {
                    "name": "mine",
                    "kind": "allow",
                    "enabled": True,
                    "rules": ["@@||example.org^"],
                },
            },
        }
        self.nodes = {
            NODE_A: {"site": "alpha", "role": "primary", "up": True, "ready": True},
            NODE_B: {"site": "beta", "role": "replica", "up": True, "ready": True},
        }
        for method in ("get", "post", "put", "delete"):
            mock.request(method, re.compile(".*"), side_effect=self.answer)

    async def answer(
        self, method: str, url: URL, data: Any
    ) -> AiohttpClientMockResponse:
        """Answer one request."""
        origin = str(url.origin())
        path = url.path.removeprefix("/api/v1")
        if origin == PUSH_URL:
            self.pushes.append(deepcopy(data))
            return AiohttpClientMockResponse(
                method, url, status=HTTPStatus.CREATED, json={}
            )
        if origin in self.down:
            raise ClientConnectorError(Mock(), OSError())
        # The mocker logs a request, headers included, before asking for the answer.
        headers = self.mock.mock_calls[-1][3]
        assert headers["Authorization"].startswith("Bearer ")
        if method.upper() != "GET":
            assert headers["X-Telltale-Reason"]
        self.calls.append((method.upper(), path, deepcopy(data)))
        self.origin = origin
        try:
            if not self.token_ok:
                raise Refused(401, "invalid or expired API token")
            if path in self.forbidden:
                raise Refused(403, "this needs the operator role", "Ask an admin.")
            if path in self.missing:
                raise Refused(404, f"no API route `{path}`")
            body = getattr(self, method.lower())(path, url.query, data, headers)
            status = HTTPStatus.OK
        except Refused as err:
            body, status = err.body, err.status
        return AiohttpClientMockResponse(
            method, url, status=status, text=json.dumps(body)
        )

    def get(self, path: str, query: Any, data: Any, headers: Any) -> Any:  # noqa: PLR0911, PLR0912
        """Reads."""
        match path.strip("/").split("/"):
            case ["auth", "me"]:
                return {"id": 1, "username": "x", "role": self.role, "via": "token"}
            case ["system", "health"]:
                return {
                    **self.health,
                    "maintenance": list(self.maintenance.values()),
                }
            case ["system", "info"]:
                return {
                    "version": self.node_version,
                    "node": self.host_names[self.origin],
                    "filterNames": 1234,
                    "build": {"install": "container"},
                    "update": self.update,
                    "cluster": {
                        "clusterId": "c1",
                        "nodeId": NODE_A if self.origin == URL_A else NODE_B,
                    }
                    if self.cluster
                    else None,
                }
            case ["stats", "summary"]:
                assert query["from"] == "-24h"
                return {
                    "queries": 1000,
                    "blocked": 250,
                    "blockedPercent": 25.0,
                    "cached": 500,
                    "cacheHitPercent": 66.6,
                    "forwarded": 250,
                    "nxdomain": 5,
                    "servfail": 0,
                    "activeClients": 12,
                    "latency": [
                        {"key": "cache/udp", "count": 10, "p50Ms": 0.1},
                        {"key": "upstream/udp", "count": 30, "p50Ms": 10.0},
                        {"key": "upstream/doh", "count": 10, "p50Ms": 30.0},
                    ],
                }
            case ["stats", "top"]:
                assert (query["from"], query["limit"]) == ("-24h", "10")
                return {"items": self.top[query["kind"]]}
            case ["blocking"]:
                return {"items": [{"node": "alpha", "pauses": self.pauses}]}
            case ["groups"]:
                return {"items": self.group_infos()}
            case ["lists"]:
                return {
                    "items": [
                        {
                            "name": d["name"],
                            "kind": d["kind"],
                            "enabled": d["enabled"],
                            "source": d.get("url", "inline"),
                            "state": "ok",
                        }
                        for d in self.definitions["list"].values()
                    ]
                }
            case ["cluster"]:
                nodes = [
                    {
                        "nodeId": node_id,
                        "version": self.node_version,
                        "qps": 1.5,
                        "servfailPercent": 0.0,
                        "upstreamP90Ms": 12.0,
                        "ephemeral": False,
                        "witness": False,
                        "maintenance": self.maintenance.get(node_id),
                        **node,
                    }
                    for node_id, node in self.nodes.items()
                ]
                return {
                    "enabled": self.cluster,
                    "nodes": nodes if self.cluster else [],
                }
            case ["analytics", "anomalies"]:
                assert query["acknowledged"] == "false"
                return {"items": self.anomalies}
            case ["upstreams"]:
                return {"items": self.upstreams}
            case ["alerts"]:
                evaluating = self.origin == self.primary
                return {
                    "evaluating": evaluating,
                    "firing": self.firing if evaluating else [],
                    "deliveries": [],
                    "maintenance": [],
                }
            case ["services"]:
                # Older versions have neither `source` nor services of your own.
                new = {} if self.node_version < "0.15" else {"source": "custom"}
                return {
                    "items": [
                        {"id": i, "name": n, **new} for i, n in self.services.items()
                    ]
                }
            case ["nodes", node, "update"]:
                return {"node": node, "version": self.node_version, **self.install}
            case ["config", "entries"]:
                kind = query["kind"]
                return {
                    "items": [
                        {"kind": kind, "name": name, "definition": definition}
                        for name, definition in self.definitions[kind].items()
                    ]
                }
        raise Refused(404, f"no API route `{path}`")

    def group_infos(self) -> list[dict[str, Any]]:
        """Groups as the API reports them; `default` always exists."""
        groups = {"default": {"priority": -2147483648}, **self.definitions["group"]}
        return [
            {
                "name": name,
                "priority": d.get("priority", 0),
                "blockedServices": d.get("blocked_services", []),
                "safeSearch": d.get("safe_search", False),
                "youtubeRestrict": d.get("youtube_restrict", "strict")
                if d.get("safe_search")
                else None,
                "queries24h": 100,
                "blocked24h": 20,
                "devicesThisHour": 3,
            }
            for name, d in groups.items()
        ]

    def post(self, path: str, query: Any, data: Any, headers: Any) -> Any:  # noqa: PLR0911
        """Actions."""
        match path.strip("/").split("/"):
            case ["blocking", "pause"]:
                end = dt_util.utcnow() + timedelta(minutes=data["minutes"])
                self.pauses = [
                    p for p in self.pauses if p["group"] != data.get("group")
                ]
                self.pauses.append(
                    {"group": data.get("group"), "until": end.isoformat()}
                )
                return {"items": []}
            case ["analytics", "anomalies", "acknowledge"]:
                self.anomalies = [
                    a for a in self.anomalies if a["id"] not in data["ids"]
                ]
                return {"acknowledged": len(data["ids"])}
            case ["analytics", "anomalies", "relearn"]:
                if self.node_version < "0.15":
                    raise Refused(404, f"no API route `{path}`")
                if data["client"] == "garden-camera":
                    raise Refused(404, "no such device", "Use its address.")
                self.relearned.append(deepcopy(data))
                return {
                    "applied": self.has_baselines,
                    "quiet": {"rateSpikeHours": 72},
                    "nodes": [
                        {
                            "node": n["site"],
                            # A name stands for every address the device has.
                            "devices": ["10.1.1.60", "10.1.1.61"]
                            if data["client"] == "nas"
                            else [data["client"]],
                            **self.relearn_says.get(n["site"], {}),
                        }
                        for n in self.nodes.values()
                    ],
                }
            case ["blocking", "resume"]:
                self.pauses = [
                    p
                    for p in self.pauses
                    if "group" in data and p["group"] != data["group"]
                ]
                return {"items": []}
            case ["nodes", node, "maintenance"]:
                self.maintenance[node] = {
                    "until": "2026-12-21T23:00:00Z",
                    "reason": data["reason"],
                }
                return {"active": True}
            case ["nodes", node, "drill"]:
                self.maintenance[node] = {
                    "until": "2026-12-21T23:00:00Z",
                    "reason": f"failover drill: {data['reason']}",
                }
                return {"node": node, "handover": "declined"}
            case ["nodes", node, "update"]:
                self.install["pending"] = {"to": data["to"]}
                return {"node": node, "state": "requested"}
            case ["cache", "flush"]:
                assert data == {}
                nodes = [
                    {"node": n["site"], "error": self.flush_errors.get(n["site"])}
                    for n in self.nodes.values()
                ]
                return {"totalRemoved": 3, "nodes": nodes}
            case ["annotations"]:
                assert 0 < len(data["text"]) <= 200
                assert "\n" not in data["text"]
                self.notes.append(data["text"])
                return {"kind": "note", "text": data["text"]}
            case ["lists", name, "refresh"]:
                return {"list": name, "ok": self.refresh_ok, "detail": "timed out"}
        raise Refused(404, f"no API route `{path}`")

    def delete(self, path: str, query: Any, data: Any, headers: Any) -> Any:
        """End maintenance or a drill, or remove a rule or mute."""
        section, name = path.strip("/").split("/")[:2]
        if section in ("rules", "anomaly-mutes"):
            entries = self.rules if section == "rules" else self.mutes
            if name not in entries:
                raise Refused(404, f"no such entry `{name}`")
            del entries[name]
            return {"applied": True}
        del self.maintenance[path.split("/")[2]]
        return {"active": False}

    def put(self, path: str, query: Any, data: Any, headers: Any) -> Any:
        """Replace a definition, as TelltaleDNS does: what isn't sent is gone."""
        section, name = path.strip("/").split("/")
        if section in ("rules", "anomaly-mutes"):
            (self.rules if section == "rules" else self.mutes)[name] = deepcopy(data)
            return {"applied": True, "configVersion": self.version}
        entries = self.definitions[section.removesuffix("s")]
        dry = query.get("dryRun") == "true"
        before = deepcopy(entries.get(name))
        if not dry:
            if self.meanwhile:
                change, self.meanwhile = self.meanwhile, None
                change()
                self.version += 1
            if headers["If-Match"] != str(self.version):
                raise Refused(412, "the configuration changed")
            entries[name] = {**data, "name": name}
            self.version += 1
        return {"applied": not dry, "before": before, "configVersion": self.version}

    def writes(self) -> list[tuple[str, str, Any]]:
        """Every change that was sent, dry runs included."""
        return [c for c in self.calls if c[0] != "GET"]
