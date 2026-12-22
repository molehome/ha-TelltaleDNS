# TelltaleDNS for Home Assistant

See how your DNS is doing, hear about it when a device starts behaving oddly, and control blocking for each group of devices. This connects Home Assistant to [TelltaleDNS](https://github.com/paimonsoror/telltaledns), a self-hosted DNS resolver and ad blocker.

> This is a community integration. It isn't made by the TelltaleDNS project.

<img src="docs/img/controls.webp" width="640" alt="Two cards in Home Assistant. Left: the TelltaleDNS service with a blocking switch and sensors for active devices, blocked queries, cache hits, health and latency. Right: the group kids, with switches to block Roblox, TikTok and YouTube, a blocking switch, safe search and a YouTube restriction.">

## What you can do with it

- **Pause blocking for just the TV**, for ten minutes, while everyone else stays protected.
- **Block YouTube on the children's tablets** until homework is done, from any automation or dashboard.
- **Get told when a camera starts contacting somewhere new**, using TelltaleDNS's own anomaly detection.
- **Hear about a dead DNS server**, even when it's the one that sends TelltaleDNS's alerts.

## Install

You need Home Assistant 2026.10 or later, and TelltaleDNS 0.13.0 or later.

1. In Home Assistant open **HACS** (or **Marketplace**), then the menu ⋮ → **Custom repositories**.
2. Add `https://github.com/molehome/ha-TelltaleDNS` with type **Integration**.
3. Find **TelltaleDNS**, select **Download**, then restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration → TelltaleDNS**.

To install by hand, copy `custom_components/telltaledns` into your `config/custom_components/` folder and restart.

### The API token

Make one in TelltaleDNS under **Settings → API tokens**.

| You want to | Kind of token | What it can't do |
| --- | --- | --- |
| Only look | Chosen permissions: `analytics:read`, `config:read` | Change anything, or read the query log |
| Look and control | Chosen permissions: those two, plus `ops:pause`, `ops:maintenance`, `ops:anomalies`, `config:write:groups`, `config:write:lists` | Pause for more than an hour, refresh lists, or read the query log |
| Also run failover drills | The same, plus `ops:drill` | As above |
| Everything except updates | Role: **write** | Install updates. It can read the query log, though this integration never does |
| Install updates too | Role: **admin** | Nothing: it can do whatever you can. Best avoided |

Home Assistant keeps the token in its own storage, so it's in your backups too. With a plain `http://` address, the token crosses your network unencrypted.

### More than one node

With a cluster, enter one node as the address and another as the **second node**. If the first can't be reached, Home Assistant reads from the second, which reports the first as down. This matters because TelltaleDNS sends its own alerts from the primary only.

Nodes are named after their site. If several share a site, the two whose addresses you entered go by their own host name instead (or their address, if the host name is only a container ID), and any others get part of their node ID.

## What you get

**Always**

| | |
| --- | --- |
| Health | Healthy, degraded or severe, with the reasons |
| Statistics, last 24 hours | Queries, blocked, cache hits, active devices. More are there but turned off |
| Latency | Typical time to answer from upstream |
| Each node | Whether it's serving DNS, its query rate and failures, and its version |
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
| Block a service | For each group: pick services such as TikTok or Roblox in the options |
| Filter lists | A switch for each, and a button to refresh them all |
| Anomalies | Acknowledge one or all of them, so TelltaleDNS stops counting them |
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
- **Something that goes on is reported every hour.** TelltaleDNS raises a new finding for each hour a device stays unusual, and a lasting change may never become its new normal ([reported](https://github.com/paimonsoror/telltaledns/issues/251)). The event marks the same device, kind and domain as a `repeat` for 24 hours, and the phone notification skips repeats, so you hear about it once a day. To stop it altogether, mute that kind for the device in TelltaleDNS.
- **Installing updates from Home Assistant is the least tested part.** Automated tests cover it, but it hasn't yet been used on a real installation.
- **Restarting Home Assistant can look like an anomaly.** It may look up the names of many local addresses as it starts, which TelltaleDNS can report as "Looking up many local addresses" from Home Assistant's own address. That's harmless: acknowledge it, or mute that kind for Home Assistant's address in TelltaleDNS.

## Privacy

- It connects only to the addresses you enter, never to the internet.
- It never reads the query log: which device looked up what stays in TelltaleDNS.
- The top lists are off until you turn them on. They name your devices, and the domains your home looks up, but not which device looked up which. Anyone who can see your dashboards can see them. They're kept out of Home Assistant's history.
- The anomaly event does name a device and a domain, so that you can use them in an automation. They're kept out of Home Assistant's history, though an automation's trace shows them. The latest one is stored so the event survives a restart.
- Diagnostics contain counts and settings only: no names, addresses, domains or token.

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

## Top devices on a dashboard

Turn on **Show top devices and domains** in the integration's options, then add a **Markdown** card with this content. For domains, use `sensor.telltaledns_top_domains_24_hours` or `sensor.telltaledns_top_blocked_domains_24_hours`.

```jinja
| Device | Queries |
| :-- | --: |
{% for item in state_attr('sensor.telltaledns_top_devices_24_hours', 'top') or [] -%}
| {{ item.name }} | {{ '{:,}'.format(item.queries) }} |
{% endfor %}
```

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

How the code is laid out, what to keep, and how to release: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

[MIT licence](LICENSE). Report security problems [privately](SECURITY.md).
