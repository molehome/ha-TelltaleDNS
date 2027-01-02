# TelltaleDNS for Home Assistant

[![Release](https://img.shields.io/github/v/release/molehome/ha-TelltaleDNS)](https://github.com/molehome/ha-TelltaleDNS/releases/latest)
[![Validate](https://github.com/molehome/ha-TelltaleDNS/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/molehome/ha-TelltaleDNS/actions/workflows/validate.yml)
[![Live test](https://github.com/molehome/ha-TelltaleDNS/actions/workflows/live.yml/badge.svg?branch=main)](https://github.com/molehome/ha-TelltaleDNS/actions/workflows/live.yml)

See how your DNS is doing, hear about it when a device starts behaving oddly, and control blocking for each group of devices. This connects Home Assistant to [TelltaleDNS](https://github.com/paimonsoror/telltaledns), a self-hosted DNS resolver and ad blocker.

> This is a community integration. It isn't made by the TelltaleDNS project.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/dashboard-dark.webp">
  <img src="docs/img/dashboard-light.webp" alt="A Home Assistant dashboard with made-up devices: DNS health and statistics, two nodes serving, switches to block TikTok, Roblox and YouTube for the group Kids, and an alert that Garden Camera asked for many names that don't exist.">
</picture>

_A dashboard you can build with it. Every device and number is made up._

[Install](#install) · [API token](#the-api-token) · [What you get](#what-you-get) · [Automations](#ready-made-automations) · [Privacy](#privacy) · [Troubleshooting](#troubleshooting)

## What you can do with it

- **Pause blocking for just the TV**, for ten minutes, while everyone else stays protected.
- **Unbreak one website for half an hour**, without turning off blocking for everything else.
- **Block YouTube on the children's tablets** until homework is done, from any automation or dashboard.
- **Get told when a camera starts contacting somewhere new**, using TelltaleDNS's own anomaly detection.
- **Hear about a dead DNS server**, even when it's the one that sends TelltaleDNS's alerts.

## Install

You need Home Assistant 2026.10 or later, and TelltaleDNS 0.13.0 or later.

From 0.15.1 on, the first two numbers of a version say which TelltaleDNS it was made for: 0.16.x is for TelltaleDNS 0.16, for example. Older TelltaleDNS versions keep working, without what is new in TelltaleDNS since.

1. In Home Assistant open **HACS** (or **Marketplace**, its name since Home Assistant 2026.11).
2. Search for **TelltaleDNS**, select **Download**, then restart Home Assistant.
3. Make an [API token](#the-api-token) in TelltaleDNS.
4. Go to **Settings → Devices & services → Add integration → TelltaleDNS**, and enter the address and the token.

| You're asked for | |
| --- | --- |
| Address | Where you open TelltaleDNS's web page, such as `http://192.168.1.2:8053` |
| Second node | Optional: [another node of the same cluster](#more-than-one-node) |
| API token | The one you made in step 3 |
| Check the HTTPS certificate | Turn it off only for a certificate you made yourself |
| Let Home Assistant make changes | Off by default. Turn it on for the controls; the token must allow changes too |

To install by hand, copy `custom_components/telltaledns` into your `config/custom_components/` folder and restart.

### The API token

Home Assistant signs in to TelltaleDNS with an API token. Make one just for Home Assistant, with only the permissions it needs:

1. In TelltaleDNS open **Settings → API tokens**.
2. Give it a name, such as `home-assistant`, and set **Kind** to **chosen permissions (an agent token)**.
3. Tick the permissions from the table below, and nothing else.
4. Leave the group on **All groups** and the requests per minute as they are.
5. Choose when it expires. When it does, Home Assistant asks you for a new one.
6. Select **Create token** and copy it straight away: it starts with `tt_` and is shown only once.

| Permission | Needed for | Read only | With controls |
| --- | --- | :-: | :-: |
| `analytics:read` | Health, statistics, nodes, versions, anomalies, whether blocking is on, top lists | ✓ | ✓ |
| `config:read` | Groups, filter lists, the services you can block, upstream servers and active alerts | ✓ | ✓ |
| `ops:pause` | Pausing blocking | | ✓ |
| `ops:anomalies` | Acknowledging anomalies | | ✓ |
| `ops:maintenance` | Maintenance | | ✓ |
| `config:write:groups` | Safe search, YouTube restriction and blocked services | | ✓ |
| `config:write:lists` | Turning filter lists on and off | | ✓ |
| `config:write:rules` | Allowing and blocking single domains | | ✓ |
| `config:write:anomalies` | Muting anomalies and relearning devices | | ✓ |
| `ops:cache` | Flushing the cache | | ✓ |
| `ops:annotate` | Chart notes | | ✓ |
| `ops:drill` | Failover drills | | Only if you want them |

A control whose permission is missing says so when you use it; the others keep working.

Don't tick `querylog:read`: this integration never reads the query log.

A token with chosen permissions can pause blocking for an hour at most, can't refresh filter lists and can't install updates. For those, set **Kind** to **a role** instead:

| Role | Adds | Bear in mind |
| --- | --- | --- |
| **write** | Pauses of up to 24 hours, and refreshing filter lists | It could also read the query log |
| **admin** | Installing TelltaleDNS updates, on native installs | It can do nearly everything you can. Best avoided |

Your own TelltaleDNS account needs the operator role to make a token that changes things, and the admin role for an admin token.

**Keeping it safe**

- Home Assistant keeps the token in its own storage, so it's in your backups too. It's never shown again, logged, or put in diagnostics.
- With a plain `http://` address the token crosses your network unencrypted. Use `https://` if others share your network.
- **To change the token or its permissions,** make a new one, then go to **Settings → Devices & services → TelltaleDNS → ⋮ → Reconfigure** and enter it. Then revoke the old one in TelltaleDNS.
- **If it leaks,** revoke it in TelltaleDNS under **Settings → API tokens**. It stops working at once.

### More than one node

With a cluster, enter one node as the address and another as the **second node**. If the first can't be reached, Home Assistant reads from the second, which reports the first as down. This matters because TelltaleDNS sends its own alerts from the primary only.

Nodes are named after their site. If several share a site, the two whose addresses you entered go by their own host name instead (or their address, if the host name is only a container ID), and any others get part of their node ID.

## Options

**Settings → Devices & services → TelltaleDNS → Configure**

| Option | |
| --- | --- |
| Let Home Assistant make changes | Adds the controls. Without it, the integration never sends a change |
| Turning blocking off lasts | How long the blocking switches pause it: 60 minutes unless you change it |
| Services to show as switches | Each group gets a switch for every service you pick, such as YouTube |
| Show top devices and domains | Adds the [top lists](#top-devices-on-a-dashboard) |

## What you get

Most of it is read every 30 seconds; versions, filter lists and top lists every 10 minutes.

**Always**

| | |
| --- | --- |
| Health | Healthy, degraded or severe, with the reasons |
| Statistics, last 24 hours | Queries, blocked, cache hits, active devices. More are there but turned off |
| Latency | Typical time to answer from upstream |
| Each node | Whether it's serving DNS, its query rate and failures, and its version |
| Upstream servers | For each one, whether TelltaleDNS trusts it to answer, and how fast it is, [as one node sees it](#good-to-know) |
| Active alerts | How many of TelltaleDNS's own alerts are firing. The `alerts` attribute says which |
| Unacknowledged anomalies | How many findings nobody has looked at yet. The `findings` attribute lists them, newest first and 50 at most, each with its device, address, kind, explanation and, after a relearn from Home Assistant, until when the device is learning again (`relearning_until`) |
| Device anomaly | An event for each new finding, with the device, domain, an explanation and whether it's a repeat |
| Blocking | Whether it's on, for everyone and for each group, and when a pause ends |

**With "Show top devices and domains" turned on**

| | |
| --- | --- |
| Top lists, last 24 hours | The 10 busiest devices, most looked-up domains and most blocked domains. Each sensor's `top` attribute holds the list; [show it on a dashboard](#top-devices-on-a-dashboard) |

**With "Let Home Assistant make changes" turned on**

| | |
| --- | --- |
| Blocking | A switch for everyone, and one for each group |
| Safe search and YouTube restriction | For each group |
| Block a service | For each group: pick services such as TikTok or Roblox in the options, or your own (TelltaleDNS 0.15.0 or later) |
| A single domain | [Allow or block it](#allow-or-block-a-domain), for everyone, a group or a device |
| Filter lists | A switch for each, and a button to refresh them all |
| Anomalies | Acknowledge one or all of them, so TelltaleDNS stops counting them |
| Mute anomalies | [Stop the ones you understand](#mute-an-anomaly) from counting |
| Relearn a device | [Teach TelltaleDNS its new usual traffic](#relearn-a-device) after a lasting change. Needs TelltaleDNS 0.15.0 or later |
| Cache | A button that makes every node forget its cached answers, for after a DNS change |
| Chart note | Send it a message with `notify.send_message`, such as "Router restarted", and TelltaleDNS marks that moment on its charts. One line, 200 characters at most |
| Maintenance | A switch for each node. It mutes alerts about the node, which keeps answering DNS |
| Failover drill | A switch for each node of a cluster: the node [really stops answering](#good-to-know) for a minute. Turned off until you enable the entity |
| Updates | Installs a new version, on native installs with an admin token. For Docker, pull the new image yourself |

It's off by default. Without it, the integration never sends a change.

## Good to know

- **Blocking can't be turned off for good.** TelltaleDNS always turns it back on, after 24 hours at most. The switch pauses it for the time set in the options (60 minutes unless you change it).
- **Turning the main blocking switch on ends every pause**, including any for a single group.
- **Changes to groups and lists are saved in TelltaleDNS and win over its configuration file.** If you manage TelltaleDNS from a file or Git, later edits to that group in the file have no effect until you remove the override in TelltaleDNS.
- **A blocked service or safe search can take a minute to be noticed**, because devices remember earlier answers.
- **YouTube restriction needs safe search.** It's unavailable while safe search is off.
- **Most anomalies need a learning period** in TelltaleDNS, 7 days by default. A burst of names that don't exist is reported from the start. Findings that already existed when Home Assistant started don't trigger the event.
- **A failover drill takes DNS away on purpose.** It shows whether your devices switch to the other node. Devices without a second DNS server lose DNS until it ends, by itself after a minute (5 at most with the action), or when you turn the switch off. TelltaleDNS refuses one when no other node can answer, and allows one every 10 minutes. Try it on [one group](#actions) first; the report is on TelltaleDNS's Cluster page.
- **Something that goes on is reported every hour.** TelltaleDNS raises a new finding for each hour a device stays unusual, and doesn't learn from those hours, so a lasting change never becomes normal by itself. The event marks the same device, kind and domain as a `repeat` for 24 hours, and the phone notification skips repeats, so you hear about it once a day. To stop it altogether, [relearn the device](#relearn-a-device) if its traffic is steadily higher now, or [mute that kind](#mute-an-anomaly) if it comes in occasional bursts.
- **Blocked services of your own** (TelltaleDNS 0.15.0 or later) are in the options beside the built-in ones. When you rename one in TelltaleDNS, its switches follow within 10 minutes and keep their entity IDs. When you delete one, its switches go too.
- **Installing updates from Home Assistant is the least tested part.** Automated tests cover it, but it hasn't yet been used on a real installation.
- **Restarting Home Assistant can look like an anomaly.** It may look up the names of many local addresses as it starts, which TelltaleDNS can report as "Looking up many local addresses" from Home Assistant's own address. That's harmless: acknowledge it, or [mute that kind](#mute-an-anomaly) for Home Assistant's address.
- **Each node judges the upstream servers for itself.** You see the view of the node Home Assistant is connected to, which is the first address while that answers.
- **Only the primary checks TelltaleDNS's alert rules.** Active alerts is unknown while neither address you entered is the primary.

## Privacy

- It connects only to the addresses you enter, never to the internet.
- It never reads the query log: which device looked up what stays in TelltaleDNS.
- The top lists are off until you turn them on. They name your devices, and the domains your home looks up, but not which device looked up which. Anyone who can see your dashboards can see them. They're kept out of Home Assistant's history.
- The anomaly event does name a device and a domain, so that you can use them in an automation. They're kept out of Home Assistant's history, though an automation's trace shows them. The latest one is stored so the event survives a restart.
- Active alerts and the list of unacknowledged anomalies can name devices, nodes and domains. They're kept out of the history too, and an upstream server's address, which can hold an account ID, is never shown.
- Diagnostics contain counts and settings only: no names, addresses, domains or token.

**Download counts.** HACS downloads the integration from GitHub, which counts how often each release is fetched. We see only that total, never who, and use it to know roughly how many homes use this.

## Ready-made automations

Import one, pick your entities, and save. No YAML needed.

| Blueprint | What it does | |
| --- | --- | --- |
| Unusual device | A phone notification when a device behaves unusually, once a day at most for the same thing, with an optional **Acknowledge** button | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmolehome%2Fha-TelltaleDNS%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ftelltaledns%2Fdevice_anomaly.yaml) |
| DNS needs a look | Tells you when TelltaleDNS isn't healthy or can't be reached, and when it's back | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmolehome%2Fha-TelltaleDNS%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ftelltaledns%2Fdns_health.yaml) |
| Pause blocking | A script that pauses blocking for ten minutes, or as long as you like, for everyone or one group | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmolehome%2Fha-TelltaleDNS%2Fblob%2Fmain%2Fblueprints%2Fscript%2Ftelltaledns%2Fpause_blocking.yaml) |

The first one sends the device and domain through Apple's or Google's push service, as every Home Assistant phone notification does.

## Actions

| Action | Use it on | |
| --- | --- | --- |
| `telltaledns.pause_blocking` | A blocking switch | For a set time |
| `telltaledns.acknowledge_anomalies` | The device anomaly event | Some findings, or all of them, with an optional note |
| `telltaledns.allow_domain`, `telltaledns.block_domain` | A blocking switch | [For everyone, a group or a device](#allow-or-block-a-domain) |
| `telltaledns.remove_domain_rule` | A blocking switch | Undoes either |
| `telltaledns.mute_anomalies`, `telltaledns.unmute_anomalies` | The device anomaly event | [For some devices or groups](#mute-an-anomaly) |
| `telltaledns.relearn_device` | The device anomaly event | [For one device](#relearn-a-device), after a lasting change |
| `telltaledns.start_maintenance` | A maintenance switch | For a set time, with an optional reason |
| `telltaledns.start_drill` | A failover drill switch | For 15 seconds to 5 minutes, for everyone or one group |

For example, block YouTube for the group `kids` on school nights:

```yaml
alias: Homework time
triggers:
  - trigger: time
    at: "16:00:00"
    id: "on"
  - trigger: time
    at: "18:00:00"
    id: "off"
conditions:
  - condition: time
    weekday: [mon, tue, wed, thu]
actions:
  - action: "switch.turn_{{ trigger.id }}"
    target:
      entity_id: switch.group_kids_block_youtube
```

Your entity names will differ: they follow your group and node names.

### Allow or block a domain

Use the main blocking switch for everyone, or a group's switch for that group. Add `device` for one device only. The domain's subdomains are included, and the rule beats every filter list.

This script lets a shop work for half an hour:

```yaml
alias: Let the shop work
sequence:
  - action: telltaledns.allow_domain
    target:
      entity_id: switch.telltaledns_blocking
    data:
      domain: shop.example.com
      duration: "00:30:00"
```

- Without `duration` the rule stays until you remove it, with `telltaledns.remove_domain_rule` and the same switch, domain and device.
- Allowing a domain and then blocking it for the same people replaces the rule. A device's rule beats its group's, which beats everyone's.
- `device` is an address, or a name you gave the device in TelltaleDNS. Names it got from your router don't work here.
- `telltaledns.remove_domain_rule` only removes rules made from Home Assistant.

### Mute an anomaly

When you know why a device does something unusual, mute that kind for it:

```yaml
action: telltaledns.mute_anomalies
target:
  entity_id: event.telltaledns_device_anomaly
data:
  kind: reverse_sweep
  device: 192.168.1.20
  duration:
    days: 30
  note: The backup looks up every address
```

TelltaleDNS still records it, but it no longer counts as an anomaly or raises an alert. **A mute hides the real thing too**, so keep it to one kind and one device, and give it an end. `telltaledns.unmute_anomalies` with the same kinds, devices and groups removes it.

### Relearn a device

When a device's traffic has changed for good, such as a new backup job that runs all day, have TelltaleDNS learn what is usual for it again. This needs TelltaleDNS 0.15.0 or later on every node:

```yaml
action: telltaledns.relearn_device
target:
  entity_id: event.telltaledns_device_anomaly
data:
  device: 192.168.1.20
  note: New backup job since Monday
```

- **Do it only when you know why the traffic changed.** Whatever the device does now becomes its usual, even if it has been compromised. It can't be undone.
- **Three kinds of anomaly go quiet for the device while it learns:** unusually many queries (`rate_spike`) for about 3 days, unusually many queries to one domain (`domain_volume`) for about a day, and new domains (`drift`) for about 3 days. The others go on as before.
- **It's for a steady change.** Something that runs only now and then, such as a nightly job, is reported again afterwards: [mute it](#mute-an-anomaly) instead. Relearn while the device is doing its usual work, not while it's idle or off.
- `device` is an address, such as the event's `address`, or a name you gave the device in TelltaleDNS. Names it got from your router don't work here.
- Each node learns for itself. If one couldn't do it, the action says which: run it again once that node is back.

**To see which devices are learning,** look at the `relearning` attribute of the sensor for unacknowledged anomalies: each address, since when and until when. TelltaleDNS doesn't report this, so it only knows of devices relearned from Home Assistant, not on TelltaleDNS's own page.

There is no button for this in the phone notification on purpose: it deserves a look first.

## Top devices on a dashboard

Turn on **Show top devices and domains** in the integration's options, then add a **Markdown** card with this content. For domains, use `sensor.telltaledns_top_domains_24_hours` or `sensor.telltaledns_top_blocked_domains_24_hours`.

```jinja
| Device | Queries |
| :-- | --: |
{% for item in state_attr('sensor.telltaledns_top_devices_24_hours', 'top') or [] -%}
| {{ item.name }} | {{ '{:,}'.format(item.queries) }} |
{% endfor %}
```

## Troubleshooting

| You see | What to do |
| --- | --- |
| **TelltaleDNS doesn't accept this API token** | It was copied incompletely, or has expired or been revoked. |
| **This API token can't read statistics** | Make a token with `analytics:read`. If it has that already, check that **Allow agent tokens** is on in TelltaleDNS's settings |
| **This API token can only read** | Use a token with the change permissions, or leave **Let Home Assistant make changes** off |
| **Can't reach TelltaleDNS at this address** | Open the address in a browser. It's the web page's address (port 8053 unless you changed it), not the DNS port |
| **TelltaleDNS didn't make the change: …** | The rest of the message is TelltaleDNS's own reason, often a missing permission. [Which one?](#the-api-token) |
| **Not every TelltaleDNS node did all of it: …** | The message names the node and why. The other nodes did it. Try again once that node is back or upgraded |
| No groups or filter lists | Make a token with `config:read` |
| Active alerts is unknown | Neither address you entered is the primary, or it can't be reached. Enter the primary as the address or the second node |
| Top lists are unavailable | The token is limited to one group. Make one for **All groups** |
| No failover drill switch | You need at least two nodes. Then enable the entity on the node's device page |
| YouTube restriction is unavailable | Turn on safe search for that group |

For anything else, [open an issue](https://github.com/molehome/ha-TelltaleDNS/issues/new/choose). Attach the diagnostics file (**⋮ → Download diagnostics** on the integration): it has no names, addresses, domains or token in it.

## Remove it

Delete the integration under **Settings → Devices & services → TelltaleDNS → ⋮ → Delete**, then remove it in HACS and restart. Nothing changes in TelltaleDNS: pauses and maintenance end by themselves, and group settings, list settings, domain rules and mutes you made stay until you remove them there. Revoke the API token there too.

## Development

```sh
python -m pip install -r requirements_test.txt
python -m pytest
```

The live tests start a real two-node TelltaleDNS cluster on your machine and check every change with DNS queries. On GitHub they run on every push, and every day against the newest TelltaleDNS release:

```sh
python scripts/fetch_telltale.py ./telltale
TELLTALE_BIN=$PWD/telltale python -m pytest tests/test_live.py
```

How the code is laid out, what to keep, and how to release: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). What is planned for later: [docs/BACKLOG.md](docs/BACKLOG.md).

Want to help? See [CONTRIBUTING.md](CONTRIBUTING.md), which also says [how people are credited](CONTRIBUTING.md#credit).

[MIT licence](LICENSE). Report security problems [privately](SECURITY.md).
