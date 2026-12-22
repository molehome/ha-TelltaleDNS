# Development

For whoever works on this next. This repository is public: keep addresses, host names, tokens and device names from anyone's home out of it.

## Things that cost time to find out

- **Names of nodes.** The cluster API gives only a site and an ID. A node's host name comes from `/system/info`, which each node answers for itself, so only nodes with a known address can be named. Entity IDs are fixed when first created and don't follow a later name change.
- **Reasons name a site, not a node.** When nodes share a site, `binary_sensor.py` shows such a reason only on the node that isn't serving.
- **Groups and lists are replaced whole.** `api.py` does a dry run to read the full definition and version, then writes with `If-Match`. Don't shorten this: a partial write drops settings.
- **Tokens with chosen permissions** must send `X-Telltale-Reason`, can pause for 60 minutes at most, and can't refresh lists.
- **Triggering an anomaly on purpose:** at least 30 names that don't exist within a minute, then another query from the same device in a later minute, or it's never judged. Once an hour per device. `.invalid` names don't count; they're answered locally.
- **Repeated findings.** TelltaleDNS raises a finding for every hour that something goes on. `coordinator.py` marks the later ones as repeats, by device, kind and domain, counting 24 hours from the last one that wasn't. This is kept in memory, seeded at start from the findings that are still unacknowledged, so a restart can bring one extra alert.
- **Home Assistant's own start** can raise a `reverse_sweep` finding about Home Assistant.
- **A drill is reported as maintenance** whose reason starts with "failover drill". `coordinator.py` tells them apart. The cluster view still says the node is ready while one runs.
- **Drills don't hand over the primary role** (`handover: false`): only DNS is tested. TelltaleDNS refuses a second one within 10 minutes, so one test can run one drill.
- **Top lists** can't be read with a token limited to a group (HTTP 400), so a failure there never fails the reading.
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
- Anything that names devices or domains stays out of the history, and the top lists and drills are off until wanted.
- It never reads the query log, never follows redirects, and connects only to the addresses entered.
- The name is spelled **TelltaleDNS**, as the project spells it. MIT licence.
- Nobody releases, submits to HACS or contacts the maintainer without the owner's say-so.

## Releasing

1. Set the version in `custom_components/telltaledns/manifest.json` and write `docs/releases/v<version>.md`.
2. Push to `main`, and wait for Validate, Live test and CodeQL to pass.
3. Run the **Release** workflow from the Actions tab. It tags `main` with the version in `manifest.json` and publishes the notes.
