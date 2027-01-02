# Backlog

Things to do later that nobody has started, with the date they were added. This file is public: no security problems here (see [SECURITY.md](../SECURITY.md)), and no addresses, host names or device names from anyone's home.

When one is released, delete it. The release notes are the record.

| | What | Added | When |
| --- | --- | --- | --- |
| 1 | [Say when a filter list comes from a mirror](#1-say-when-a-filter-list-comes-from-a-mirror) | 2 January 2027 | If somebody asks |

## 1. Say when a filter list comes from a mirror

**Why:** since 0.15.0 TelltaleDNS downloads some lists from another address when their own fails, and `/lists` says so in `servedFrom`. It could be an attribute of each list's switch. TelltaleDNS's Lists page already shows it, and blocking works either way, so it changes nothing anyone has to do.

- [ ] Show `role`, `host` and `fallback` only. `addressError` can quote an address.

## Looked at, and not planned

- **"What caused this?" and the chart by client,** both new in 0.15.0. They could explain a spike, but they read the query log, which this integration never does.
- **CSV import of devices, proxy settings and the DNSSEC fixes** in 0.15.0. There is nothing for Home Assistant to do.
