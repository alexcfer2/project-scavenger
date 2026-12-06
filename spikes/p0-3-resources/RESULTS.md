# P0.3 resource spike — results (2026-12-06)

Disposable spike ([spike.py](spike.py)) run on the dev LXC (Proxmox unprivileged LXC, Debian 13, 2 cores,
Docker 26) in `python:3.12-slim`, with `--network host --cap-drop ALL --cap-add NET_RAW
--security-opt no-new-privileges -m 512m`. Real scan of the LXC's own /22 segment only (gentle, ~140 pps);
the /16 test used loopback (127.42.0.0/16) so nothing left the host. Counts only; no addresses recorded.

## Memory and speed

| Step | RSS | Result |
|---|---|---|
| Python start | 23 MB | |
| + FastAPI, Pydantic, SQLAlchemy, httpx (app baseline) | 55 MB | |
| + zeroconf | 60 MB | |
| ARP sweep, own /22 (1,021 targets), raw `AF_PACKET` socket | 60 MB | 16 hosts replied, 7.4 s |
| ICMP echo, raw socket | 60 MB | works |
| Async TCP connect, 16 hosts × 5 ports, 100 workers | 60.5 MB | 24 open, 1.0 s |
| Bounded TCP queue over a **/16** (65,534 probes), 200 workers | 61.6 MB | 7.0 s, +1.1 MB: no unbounded growth |
| mDNS browse, 8 service types, 10 s | 62 MB | 13 services |
| + scapy (selective import) | 102 MB | **+40 MB** |
| + `scapy.all` | 118 MB | **+56 MB** |

Image (python:3.12-slim + deps incl. scapy): 198 MB uncompressed.

## Privileges

| Test | Result |
|---|---|
| Raw socket without `NET_RAW` | Refused (as intended) |
| Root in container, `NET_RAW` only | Works |
| Non-root user, `NET_RAW` in container, plain python | Refused (Docker doesn't give non-root users capabilities) |
| Non-root user, `NET_RAW` in container, **separate python copy with file capability `cap_net_raw+ep`** | **Works**, also with `no-new-privileges`, *but only because Docker launched it directly; see correction below* |
| Same capped binary, container without `NET_RAW` | Refused at exec |

## Conclusions

1. **512 MB is comfortable.** Discovery core plus app baseline is ~62 MB; the budget leaves room for SQLite,
   the web server and integrations. Target idle < 200 MB looks achievable.
2. **No scapy.** Own ARP/ICMP with raw sockets is ~100 lines and works; scapy costs 40–56 MB for nothing we need.
   Reconsider only for parsing exotic protocols, imported lazily in a separate process.
3. **Bounded queues work:** a /16 sweep adds about 1 MB.
4. **`NET_RAW` only** is enough for ARP, ICMP and mDNS; `NET_ADMIN` not needed (compose already updated).
5. **Privilege split is cheap:** the web app runs as a non-root user with no capabilities; discovery runs in a
   small helper process started from a capability-marked interpreter (`cap_net_raw+ep`), as the same
   non-root user. Feeds the threat model (P0.4).
6. **Unprivileged Proxmox LXC + Docker + host networking works** for all of the above.

Gotcha found: raw ARP replies don't populate the kernel ARP table; use the replies themselves.

**Correction (M2, 2026-12-06):** with `no-new-privileges`, a capability-marked program started *by another
process inside the container* does not get its capability; the test above passed only because Docker started
the program itself. Scavenger therefore runs without `no-new-privileges`, with setuid/setgid bits removed from
the image and `NET_RAW` as the only capability (THREAT-MODEL.md §3). The helper is also a small C program now,
not a capability-marked Python, so a compromised app can't run arbitrary code with `NET_RAW`.
