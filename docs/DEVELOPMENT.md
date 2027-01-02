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
- **Upstreams are one node's view.** `/upstreams` isn't merged over the cluster, so after a failover the numbers are the other node's.
- **Only the primary knows the alerts.** Elsewhere `/alerts` says `evaluating: false` with an empty list, which must not be shown as "no alerts". `api.py` then asks the other address.
- **Rules and mutes have a name made from what they're for** (`entry_name`), so making one again replaces it and removing one needs no list. Changing how that name is made would orphan the ones people have.
- **Relearning** resets `rate_spike`, `domain_volume` and `drift` only. The request succeeds even if a node failed or did only part of it, so each node's `error` and `warning` is checked (as `error` is for the cache flush). A 404 means an unknown device or a version before 0.15.0: only `/system/info` tells which. Send the finding's `address`, not its `device`: names from the router or mDNS are refused. Keep it out of the phone notification, where one tap could make a compromised device's traffic its usual.
- **TelltaleDNS doesn't say which devices are learning again,** so `coordinator.py` keeps it in Home Assistant's storage, by address, from the answer to our own relearn. One made elsewhere is unknown here. Findings from before a relearn stay listed in TelltaleDNS until acknowledged.
- **A cluster this young has nothing to relearn,** so the live test can only check that both nodes answer and that we say so. Baselines need hours of traffic.
- **Services of people's own** (0.15.0) can be renamed and deleted. `/services` gives each a `source` only since 0.15.0, and without one a missing service isn't taken as deleted: during an upgrade the older node doesn't know them, and the switches would go.
- **Event listeners in tests** need `@callback`, or the order of events isn't guaranteed.
- **Pinned test libraries** in `requirements_test.txt` match what Home Assistant 2026.10 pins. Run the tests in a clean environment before pushing: a missing one passes locally and fails on GitHub. Dependabot proposes updates to `ruff` and the GitHub Actions only; the pinned ones are on its ignore list in `.github/dependabot.yml`, so add any new pin there too.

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
- An upstream's endpoint is never shown: it can hold an account ID.
- Releases carry `telltaledns.zip`, which HACS installs, so that GitHub counts downloads. The README says so. The integration itself reports nothing.
- It never reads the query log, never follows redirects, and connects only to the addresses entered.
- In the Marketplace (HACS) by default since 29 December 2026 (hacs/default #16991). New releases reach it by themselves, with no further review. It shows the README inside the release, so a README fix reaches people there only with a new release.
- The name is spelled **TelltaleDNS**, as the project spells it. MIT licence.
- **Version numbers follow TelltaleDNS** (the owner, 2 January 2027; before that they were 0.1.x). The first two numbers are the TelltaleDNS version a release was made for, and the last one is ours. 0.1.4 was the release for 0.15 and would have been 0.15.0, so the next one is 0.15.1, and the first for TelltaleDNS 0.16 is 0.16.0. Ours can differ from theirs in the last number. Older TelltaleDNS versions keep working as the README says.
- **When an issue or pull request is dealt with, suggest a credit** for the README's Contributors table. The owner says yes or no before anyone is added (1 January 2027). How: [CONTRIBUTING.md](../CONTRIBUTING.md#credit).
- Nobody releases, submits to HACS or contacts the maintainer without the owner's say-so.

## Next

Ideas and work for later go in [BACKLOG.md](BACKLOG.md), with the date.

## Releasing

1. Set the version, [numbered after TelltaleDNS](#decisions-to-keep), in `custom_components/telltaledns/manifest.json` and write `docs/releases/v<version>.md`. Delete what it finishes from `docs/BACKLOG.md`.
2. Push to `main`, and wait for Validate, Live test and CodeQL to pass.
3. Run the **Release** workflow from the Actions tab. It runs the checks and live tests again, tags `main` with the version in `manifest.json`, and publishes the notes with `telltaledns.zip`. Never create a release by hand: without that file nobody can install it.
