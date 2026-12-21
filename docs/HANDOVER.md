# Handover

Where this project stands, for whoever picks it up next. Last updated 21 December 2026. Delete this file, and the link to it in the README, once v0.1.0 is out.

This repository is public: keep addresses, host names, tokens and device names from anyone's home out of it, this file included.

## Status

- Everything planned for v0.1.0 is built and on `main`. **Nothing is released**: no tag, no GitHub release, not submitted to the HACS default list.
- The code last changed in `e80a587`. Hassfest, HACS validation, lint, unit tests, CodeQL and the live test all passed on it.
- Tested against TelltaleDNS 0.13.0 and 0.14.0, on throwaway two-node clusters.
- It also runs on one real home: Home Assistant 2026.12 on arm64, with a two-node Docker cluster on 0.14.0.

## Left before v0.1.0

| | Test on a real home | Done when |
| --- | --- | --- |
| 1 | **Outage alert.** Stop the replica for 7 minutes, then start it | The "DNS needs a look" alert arrives after 5 minutes, and the all-clear about 5 minutes after it's back. Real outages so far were too short to trigger it |
| 2 | **Block a service and safe search**, on a group holding one test device | Only that device is affected, and turning them off restores it |
| 3 | **Pause and resume** that group | The blocked service works during the pause and is blocked again after it |
| 4 | **Acknowledge from the phone** | Tapping the button on a new alert brings the unacknowledged count down |

Then, in this order:

1. Write to the TelltaleDNS maintainer: say the integration exists, that it's unofficial, and ask whether they're happy with the name. A courtesy, not a requirement. The owner posts it.
2. Remove the "not released yet" status from the README, and this file.
3. Check `docs/releases/v0.1.0.md`, get the owner's go-ahead, then run the **Release** workflow from the Actions tab. It tags `main` with the version in `manifest.json`.
4. Optional, later: submit to the HACS default list.

A week of running without errors is worth checking, but doesn't hold up the release.

## Already proven on a real home

- A real burst of failed lookups, an unusually busy device and a reverse-lookup sweep each raised the event and ran the phone automation.
- Each node going down briefly showed as not serving, and Home Assistant kept reading.
- Upgrading TelltaleDNS from 0.13.0 to 0.14.0 was picked up on both nodes.
- Setup came back after restarting Home Assistant, and swapping a read-only token for one with chosen permissions worked.
- Nodes that share a site show their own host names.

**Not proven anywhere:** installing a TelltaleDNS update from Home Assistant. It needs a native install and an admin token; only the unit tests cover it.

## Things that cost time to find out

- **Names of nodes.** The cluster API gives only a site and an ID. A node's host name comes from `/system/info`, which each node answers for itself, so only nodes with a known address can be named. Entity IDs are fixed when first created and don't follow a later name change.
- **Reasons name a site, not a node.** When nodes share a site, `binary_sensor.py` shows such a reason only on the node that isn't serving.
- **Groups and lists are replaced whole.** `api.py` does a dry run to read the full definition and version, then writes with `If-Match`. Don't shorten this: a partial write drops settings.
- **Tokens with chosen permissions** must send `X-Telltale-Reason`, can pause for 60 minutes at most, and can't refresh lists.
- **Triggering an anomaly on purpose:** at least 30 names that don't exist within a minute, then another query from the same device in a later minute, or it's never judged. Once an hour per device. `.invalid` names don't count; they're answered locally.
- **Home Assistant's own start** can raise a `reverse_sweep` finding about Home Assistant.
- **Event listeners in tests** need `@callback`, or the order of events isn't guaranteed.
- **Pinned test libraries** in `requirements_test.txt` match what Home Assistant 2026.10 pins. Run the tests in a clean environment before pushing: a missing one passes locally and fails on GitHub.

## Working on it

Needs Python 3.14.

```sh
python -m pip install -r requirements_test.txt
ruff check . && ruff format --check . && python -m pytest
python scripts/fetch_telltale.py ./telltale
TELLTALE_BIN=$PWD/telltale python -m pytest tests/test_live.py
```

| Where | What |
| --- | --- |
| `custom_components/telltaledns/api.py` | The client: second node, safe edits, errors |
| `.../coordinator.py` | Polling (30 seconds, slower things every 10 minutes), new anomalies, changes |
| `.../entity.py` | Devices and node names |
| `.../config_flow.py` | Setup, new token, changed address, options |
| `blueprints/` | Two automations and a script |
| `tests/fake.py` | The pretend TelltaleDNS behind the unit tests |
| `tests/test_live.py` | The tests against a real cluster |

## Decisions to keep

- Read-only unless **Let Home Assistant make changes** is on.
- It never reads the query log, never follows redirects, and connects only to the addresses entered.
- The name is spelled **TelltaleDNS**, as the project spells it. MIT licence.
- Nobody releases, submits to HACS or contacts the maintainer without the owner's say-so.
