"""A small client for the TelltaleDNS REST API."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import hashlib
import re
from typing import Any
from urllib.parse import quote

from aiohttp import (
    ClientConnectorError,
    ClientError,
    ClientResponse,
    ClientSession,
    ClientTimeout,
)
from awesomeversion import AwesomeVersion, AwesomeVersionException
from yarl import URL

from .const import DEFAULT_PORT

READ_TIMEOUT = ClientTimeout(total=20, connect=5)
# Refreshing a list downloads it; a change on a replica goes through the primary.
WRITE_TIMEOUT = ClientTimeout(total=60, connect=5)
CONFLICT_RETRIES = 3
MAX_ACKNOWLEDGE = 1000
RELEARN_VERSION = "0.15.0"

type Json = dict[str, Any]

# Docker's default host name says nothing to a person.
CONTAINER_ID = re.compile(r"[0-9a-f]{12}")


class TelltaleError(Exception):
    """Something went wrong talking to TelltaleDNS."""


class TelltaleConnectionError(TelltaleError):
    """No node could be reached, or the answer wasn't TelltaleDNS's."""


class TelltaleAuthError(TelltaleError):
    """The API token is invalid, expired or revoked."""


class TelltaleForbiddenError(TelltaleError):
    """The API token isn't allowed to do this."""


class TelltaleNotFoundError(TelltaleError):
    """No such entry, or this TelltaleDNS version has no such route."""


class TelltaleConflictError(TelltaleError):
    """The configuration changed while it was being edited."""


class TelltaleIncompleteError(TelltaleError):
    """Some nodes did what was asked, and others didn't, or not all of it."""


class TelltaleRateLimitError(TelltaleError):
    """The API token has made too many requests."""


def normalise_url(value: str) -> str:
    """Return a node's base URL, or raise ValueError.

    A bare host gets TelltaleDNS's defaults: plain HTTP on port 8053.
    """
    value = value.strip()
    bare = "://" not in value
    url = URL(f"http://{value}" if bare else value)
    if url.scheme not in ("http", "https") or not url.host:
        raise ValueError("not an http(s) address")
    if url.user or url.password or url.query_string or url.fragment:
        raise ValueError("credentials, queries and fragments aren't allowed")
    if bare and url.explicit_port is None:
        url = url.with_port(DEFAULT_PORT)
    return str(url).rstrip("/")


def _before(info: Json, version: str) -> bool:
    """Whether the node that answered runs a version older than this one."""
    try:
        return AwesomeVersion(info.get("version") or "") < AwesomeVersion(version)
    except AwesomeVersionException:
        return False


def _check_nodes(result: Json, *fields: str) -> None:
    """Raise if a node says in one of these fields that it didn't do it all.

    The request itself succeeds even then.
    """
    failed = [
        f"{node.get('node') or 'this node'}: {node[field]}"
        for node in result.get("nodes") or []
        for field in fields
        if node.get(field)
    ]
    if failed:
        raise TelltaleIncompleteError("; ".join(failed))


def check_relearn(result: Json) -> None:
    """Raise if not every node relearned the device."""
    # A node that did only part of it says so in a warning.
    _check_nodes(result, "error", "warning")
    if not result.get("applied"):
        raise TelltaleError(
            "No node has learned this device's usual traffic yet, so there is "
            "nothing to relearn"
        )


def entry_name(*parts: str) -> str:
    """Return the name of a rule or mute made here, always the same for the same parts.

    Making it again then replaces it, and it can be found again to remove it.
    """
    digest = hashlib.sha256("\0".join(parts).encode()).hexdigest()
    return f"home-assistant-{digest[:16]}"


class TelltaleClient:
    """Talks to one node, or to a backup node when the first can't be reached."""

    def __init__(self, session: ClientSession, urls: list[str], token: str) -> None:
        """Set up the client. `urls` are tried in order."""
        self._session = session
        self._urls = urls
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            # Tokens with chosen permissions must say why they change something.
            "X-Telltale-Reason": "Changed from Home Assistant",
            "X-Telltale-Client": "home-assistant",
        }
        self._active = 0
        self._config_lock = asyncio.Lock()

    @property
    def active_url(self) -> str:
        """The node that answered last."""
        return self._urls[self._active]

    def prefer_first(self) -> None:
        """Try the first node again on the next request."""
        self._active = 0

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        body: Json | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """Send one request, moving to the backup node if need be."""
        start = self._active
        order = [(start + i) % len(self._urls) for i in range(len(self._urls))]
        reading = method == "GET"
        error: Exception | None = None
        for index in order:
            try:
                async with self._session.request(
                    method,
                    f"{self._urls[index]}/api/v1{path}",
                    params=params,
                    json=body,
                    headers={**self._headers, **(headers or {})},
                    timeout=READ_TIMEOUT if reading else WRITE_TIMEOUT,
                    # Never carry the token to another address.
                    allow_redirects=False,
                ) as response:
                    result = await self._parse(response)
            except ClientConnectorError as err:
                error = err
            except (TimeoutError, ClientError) as err:
                error = err
                if not reading:
                    # The change may have been made: don't send it twice.
                    break
            else:
                self._active = index
                return result
        raise TelltaleConnectionError(
            f"Can't reach TelltaleDNS: {type(error).__name__}"
        ) from error

    @staticmethod
    async def _parse(response: ClientResponse) -> Any:
        """Return the JSON body, or raise the matching error."""
        status = response.status
        try:
            data = await response.json(content_type=None)
        except ValueError as err:
            raise TelltaleConnectionError(
                f"The answer isn't from TelltaleDNS (HTTP {status})"
            ) from err
        if status in (200, 201):
            return data
        message = f"HTTP {status}"
        if isinstance(data, dict) and data.get("detail"):
            message = str(data["detail"])
            if data.get("hint"):
                message = f"{message}. {data['hint']}"
        raise {
            401: TelltaleAuthError,
            403: TelltaleForbiddenError,
            404: TelltaleNotFoundError,
            412: TelltaleConflictError,
            429: TelltaleRateLimitError,
        }.get(status, TelltaleError)(message)

    async def _get(self, path: str, **params: str) -> Json:
        data = await self._request("GET", path, params=params or None)
        if not isinstance(data, dict):
            raise TelltaleConnectionError("The answer isn't from TelltaleDNS")
        return data

    async def _items(self, path: str, **params: str) -> list[Json]:
        return (await self._get(path, **params)).get("items") or []

    # Reads

    async def me(self) -> Json:
        """Who the token acts as."""
        return await self._get("/auth/me")

    async def info(self) -> Json:
        """Version, cluster membership and update state of the answering node."""
        return await self._get("/system/info")

    async def node_names(self) -> dict[str, str]:
        """Ask each address which node it is: names to tell nodes apart, by node ID.

        A node goes by its own name, or by its address when that name is only a
        container's ID. One that can't be reached is left out.
        """
        names: dict[str, str] = {}
        for url in self._urls:
            try:
                info = await self._only(url).info()
            except TelltaleError:
                continue
            if node_id := (info.get("cluster") or {}).get("nodeId"):
                name = info.get("node") or ""
                if not name or CONTAINER_ID.fullmatch(name):
                    name = URL(url).host or url
                names[node_id] = name
        return names

    def _only(self, url: str) -> TelltaleClient:
        """A client for one address, with no other to fall back on."""
        node = TelltaleClient(self._session, [url], "")
        node._headers = self._headers
        return node

    async def health(self) -> Json:
        """How the deployment is doing, and why."""
        return await self._get("/system/health")

    async def summary(self) -> Json:
        """Totals for the last 24 hours."""
        return await self._get("/stats/summary", **{"from": "-24h"})

    async def cluster(self) -> Json:
        """Every node of the cluster."""
        return await self._get("/cluster")

    async def blocking(self) -> list[Json]:
        """Active pauses, per node."""
        return await self._items("/blocking")

    async def groups(self) -> list[Json]:
        """Device groups and their settings."""
        return await self._items("/groups")

    async def lists(self) -> list[Json]:
        """Filter lists."""
        return await self._items("/lists")

    async def services(self) -> list[Json]:
        """Services a group can block."""
        return await self._items("/services")

    async def anomalies(self) -> list[Json]:
        """Unacknowledged device anomalies of the last 7 days."""
        return await self._items("/analytics/anomalies", acknowledged="false")

    async def top(self, kind: str, limit: int) -> list[Json]:
        """The busiest devices or domains of the last 24 hours, busiest first."""
        return await self._items(
            "/stats/top", kind=kind, limit=str(limit), **{"from": "-24h"}
        )

    async def upstreams(self) -> list[Json]:
        """The servers the answering node asks, and how they are doing."""
        return await self._items("/upstreams")

    async def alerts(self) -> list[Json] | None:
        """Alerts firing now, or None if no node that can be reached knows.

        Only the primary checks the alert rules, and it may be the other address.
        """
        status = await self._get("/alerts")
        if status.get("evaluating"):
            return status.get("firing") or []
        for url in self._urls:
            if url == self.active_url:
                continue
            try:
                status = await self._only(url)._get("/alerts")
            except TelltaleError:
                continue
            if status.get("evaluating"):
                return status.get("firing") or []
        return None

    async def node_update(self, node: str) -> Json:
        """A node's version and update state."""
        return await self._get(f"/nodes/{quote(node, safe='')}/update")

    # Changes

    async def pause(self, minutes: int, group: str | None = None) -> None:
        """Pause blocking for everyone, or for one group."""
        body: Json = {"minutes": minutes}
        if group is not None:
            body["group"] = group
        await self._request("POST", "/blocking/pause", body=body)

    async def resume(self, group: str | None = None) -> None:
        """End one group's pause, or every pause."""
        await self._request(
            "POST", "/blocking/resume", body={} if group is None else {"group": group}
        )

    async def start_maintenance(
        self, node: str, seconds: int | None = None, reason: str | None = None
    ) -> None:
        """Put a node in maintenance."""
        body: Json = {"reason": reason or "Started from Home Assistant"}
        if seconds is not None:
            body["forSecs"] = seconds
        await self._request(
            "POST", f"/nodes/{quote(node, safe='')}/maintenance", body=body
        )

    async def end_maintenance(self, node: str) -> None:
        """End a node's maintenance."""
        await self._request("DELETE", f"/nodes/{quote(node, safe='')}/maintenance")

    async def start_drill(
        self, node: str, seconds: int, group: str | None = None
    ) -> None:
        """Have a node stop answering everyone, or one group, for a short time."""
        body: Json = {
            "forSecs": seconds,
            "targets": "all" if group is None else {"group": group},
            "reason": "Started from Home Assistant",
            # Only DNS is tested: leave the primary where it is.
            "handover": False,
        }
        await self._request("POST", f"/nodes/{quote(node, safe='')}/drill", body=body)

    async def end_drill(self, node: str) -> None:
        """Have a node answer again before its drill is over."""
        await self._request("DELETE", f"/nodes/{quote(node, safe='')}/drill")

    async def install_update(self, node: str, version: str) -> None:
        """Ask a node to install a version."""
        await self._request(
            "POST", f"/nodes/{quote(node, safe='')}/update", body={"to": version}
        )

    async def refresh_list(self, name: str) -> Json:
        """Download one filter list now."""
        return await self._request("POST", f"/lists/{quote(name, safe='')}/refresh")

    async def acknowledge(self, ids: list[str], note: str | None = None) -> None:
        """Mark anomalies as seen."""
        for start in range(0, len(ids), MAX_ACKNOWLEDGE):
            body: Json = {"ids": ids[start : start + MAX_ACKNOWLEDGE]}
            if note:
                body["note"] = note
            await self._request("POST", "/analytics/anomalies/acknowledge", body=body)

    async def set_rule(self, name: str, rule: Json) -> None:
        """Allow or block a domain, or replace the rule with this name."""
        await self._request("PUT", f"/rules/{quote(name, safe='')}", body=rule)

    async def delete_rule(self, name: str) -> None:
        """Remove a rule: the filter lists decide again."""
        await self._request("DELETE", f"/rules/{quote(name, safe='')}")

    async def set_mute(self, name: str, mute: Json) -> None:
        """Mute kinds of anomaly, or replace the mute with this name."""
        await self._request("PUT", f"/anomaly-mutes/{quote(name, safe='')}", body=mute)

    async def delete_mute(self, name: str) -> None:
        """Remove a mute."""
        await self._request("DELETE", f"/anomaly-mutes/{quote(name, safe='')}")

    async def relearn(self, device: str, note: str | None = None) -> Json:
        """Have every node learn a device's usual traffic again.

        Returns what each did. `check_relearn` says whether that was all of it.
        """
        body: Json = {"client": device}
        if note:
            body["note"] = note
        try:
            return await self._request(
                "POST", "/analytics/anomalies/relearn", body=body
            )
        except TelltaleNotFoundError as err:
            # An unknown device is a 404 too: only the version tells them apart.
            if _before(await self.info(), RELEARN_VERSION):
                raise TelltaleError(
                    f"Relearning a device needs TelltaleDNS {RELEARN_VERSION} or later"
                ) from err
            raise

    async def flush_cache(self) -> None:
        """Forget every cached answer, on every node."""
        _check_nodes(await self._request("POST", "/cache/flush", body={}), "error")

    async def add_note(self, text: str) -> None:
        """Leave a note on TelltaleDNS's charts, at this moment."""
        await self._request("POST", "/annotations", body={"text": text})

    async def edit_group(
        self, name: str, edit: Callable[[Json], None], *, priority: int | None = None
    ) -> None:
        """Change some settings of a group and keep all others."""
        # `default` exists without being configured. Keep its priority if so.
        new = {} if priority is None else {"priority": priority}
        await self._edit("group", f"/groups/{quote(name, safe='')}", name, edit, new)

    async def edit_list(self, name: str, edit: Callable[[Json], None]) -> None:
        """Change some settings of a filter list and keep all others."""
        await self._edit("list", f"/lists/{quote(name, safe='')}", name, edit, None)

    async def _edit(
        self,
        kind: str,
        path: str,
        name: str,
        edit: Callable[[Json], None],
        new: Json | None,
    ) -> None:
        """Read, edit and write one definition.

        A PUT replaces the whole definition, so a setting changed elsewhere in the
        meantime must not be lost. A dry run returns the entry as it is now together
        with the configuration version; the write is refused if that has moved on.
        """
        async with self._config_lock:
            for attempt in range(CONFLICT_RETRIES):
                entries = await self._items("/config/entries", kind=kind)
                current = next(
                    (
                        e["definition"]
                        for e in entries
                        if e["name"] == name and e.get("definition")
                    ),
                    None,
                )
                if current is None:
                    if new is None:
                        raise TelltaleNotFoundError(f"There is no {kind} `{name}`")
                    current = new
                draft = {**current}
                edit(draft)
                dry = await self._request(
                    "PUT", path, params={"dryRun": "true"}, body=draft
                )
                if dry.get("before"):
                    draft = {**dry["before"]}
                    edit(draft)
                try:
                    await self._request(
                        "PUT",
                        path,
                        body=draft,
                        headers={"If-Match": str(dry["configVersion"])},
                    )
                except TelltaleConflictError:
                    if attempt == CONFLICT_RETRIES - 1:
                        raise
                else:
                    return
