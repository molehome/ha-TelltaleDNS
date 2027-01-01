# Backlog

Things to do later that nobody has started, with the date they were added. This file is public: no security problems here (see [SECURITY.md](../SECURITY.md)), and no addresses, host names or device names from anyone's home.

When one is released, delete it. The release notes are the record.

| | What | Added | When |
| --- | --- | --- | --- |
| 1 | [Relearn a device](#1-relearn-a-device) | 28 December 2026 | After TelltaleDNS 0.15.0 |
| 2 | [Switches for blocked services that were renamed or deleted](#2-switches-for-blocked-services-that-were-renamed-or-deleted) | 31 December 2026 | With 1 |
| 3 | [Say that the SERVFAIL sensor may jump](#3-say-that-the-servfail-sensor-may-jump) | 31 December 2026 | With 1 |

All three wait for TelltaleDNS 0.15.0 and go out together, probably as a small release (0.1.x, so 0.1.4 if nothing comes before it). They come from comparing its main branch on 31 December 2026 with 0.14.0, by reading the code and the API description. Our tests were not run against it. Nothing was found that breaks the integration.

**First, once 0.15.0 is out:**
- [ ] Compare its `docs/api/openapi.json` with 0.14.0's again. Details may have changed since.
- [ ] Run the live tests against it.

## 1. Relearn a device

**Why:** TelltaleDNS raises a finding for every hour that something goes on, and a lasting change may never become a device's new normal. Relearning is the lasting answer. Until then people can only mute.

A new action, `telltaledns.relearn_device`, using `POST /api/v1/analytics/anomalies/relearn`.

- [ ] **Permission:** `config:write:anomalies`, which mutes already need, so nobody needs a new token. Check it against the release.
- [ ] **Send the finding's `address`, not its `device` name.** TelltaleDNS refuses names that came from the router or mDNS.
- [ ] **Check every node's result,** as for the cache flush. The call can succeed although one node failed.
- [ ] **On 0.14.0 and earlier,** give a clear error that it needs 0.15.0.
- [ ] **Say what it does:** it resets only `rate_spike`, `domain_volume` and `drift`, which then stay quiet for about 72 hours, 24 hours and 3 days. It can't be undone.
- [ ] **No one-tap button in the phone notification.** If a device has been compromised, relearning makes that its new normal.
- [ ] **README:** rewrite the part that says a lasting change may never become normal. Say that relearning suits traffic that is steadily higher, and that occasional bursts still need a mute.
- [ ] Unit tests, and a live test.
- [ ] Try it on a real home before the release.

## 2. Switches for blocked services that were renamed or deleted

**Why:** custom blocked services show up in our options by themselves, but a renamed one keeps its old switch name until the integration is reloaded, and a deleted one leaves a switch that does nothing.

- [ ] Follow a new name without a reload.
- [ ] Remove the switch of a deleted service.
- [ ] Tests for both.

## 3. Say that the SERVFAIL sensor may jump

0.15.0 also counts failures of the upstream servers as SERVFAIL, so our sensor (off by default) may rise after the upgrade with nothing wrong.

- [ ] One line in the release notes. No change to the code.

## Looked at, and not planned

- **"What caused this?" and the chart by client,** both new in 0.15.0. They could explain a spike, but they read the query log, which this integration never does.
- **CSV import of devices, proxy settings and the DNSSEC fixes** in 0.15.0. There is nothing for Home Assistant to do.
