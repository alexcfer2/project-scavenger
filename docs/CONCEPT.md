# Scavenger — concept v0.1 (draft, 2026-12-06)

Status: **concept only**. No code, and no scanning of the real network, until the founder settles the open
decisions at the end.

## 1. What it is

Scavenger finds what is on a homelab network, keeps an inventory of it, draws how it connects, and reports what
changed. It answers questions like:

- What is at 192.168.1.x, and what is it (VM, container, phone, IoT plug)?
- Which Proxmox guest runs which service, on which ports?
- What appeared, disappeared or changed since yesterday?
- What depends on what (HA → MQTT broker, mail → Cloudflare tunnel)?

## 2. Principles

1. **Read-only.** Scavenger never changes a device, service or config. It only looks.
2. **Scoped by an allowlist.** It touches only the networks and hosts named in its config. Anything outside
   scope is ignored, even if it shows up passively.
3. **Passive first, active by permission.** Listening and reading existing tables come first. Active probing
   (ping sweeps, port checks) is opt-in per subnet, rate-limited, and logged.
4. **Simulated mode first.** Development and tests run against a simulated network (fixtures), as the AI-BOS
   pilot boundary requires (Master_Design §22.6).
5. **No secrets in the repo.** Collector credentials (Proxmox, HA, router) live outside git, read-only tokens only.
6. **Explainable.** Every fact in the inventory records where it came from and when ("seen in ARP on CT 209,
   2026-12-06 10:14").

## 3. How it discovers things

| Tier | Source | Gives | Risk |
|---|---|---|---|
| 0 Simulated | Fixture files describing a fake lab | Everything, for tests | None |
| 1 Passive | ARP/neighbour table of the host it runs on; mDNS/SSDP/DHCP broadcasts it hears | IP, MAC, vendor (OUI), hostname, advertised services | Very low |
| 2 Authenticated, read-only | Proxmox API (read-only token), HA REST API, router/DHCP lease list, SSH facts from known servers | Guests, IPs, services, entities, leases | Low; needs tokens |
| 3 Active, scoped | Ping/ARP sweep of an allowlisted subnet; TCP connect to a small port list | Hosts that are quiet; open ports | Medium; opt-in |

No OS fingerprinting, vulnerability scanning or brute forcing. Those are out of scope.

## 4. What it produces

- **Inventory**: one record per device/guest/service, merged across sources (same MAC/IP/hostname = same thing),
  with first-seen, last-seen and source history.
- **Topology**: a graph of host → guest → service, plus "talks to" links where a collector knows them.
  Rendered as a web page (and exportable as Mermaid/JSON).
- **Changes**: a daily diff (new, gone, changed IP/ports), sent by email via `worker-mail` or to Home Assistant
  as a notification/sensor.
- **Labels**: the user can name and tag devices ("Mickle's phone", "solar inverter"); labels survive rescans.

## 5. Shape (proposed)

- Python, single process: collectors → normaliser/merger → SQLite → small web UI + JSON API.
- Each collector is a plug-in with a declared tier, so config can say "tiers 0–2 only".
- Runs as a scheduled job (e.g. every 15 min passive, daily active if enabled).
- Packaged as a container; runs in its own LXC or on an existing host (decision D3).

## 6. MVP (after decisions)

1. Simulated lab fixture + data model + merger + tests.
2. Tier 1 collector (local ARP/neighbour table) and Tier 2 Proxmox + HA collectors.
3. Inventory web page + topology view + daily change email.

Tier 3 (active) comes after the MVP and only if D2 allows it.

## 7. Open decisions (founder)

- **D1 Relation to AI-BOS.** Standalone project like Echo, or the AI-BOS greenfield pilot product? (The design
  doc lists homelab discovery as a candidate, not an approved mandate.)
- **D2 Active probing.** Allowed at all? If yes, which subnets (e.g. 192.168.1.0/24 only) and how often?
- **D3 Where it runs.** On this machine (CT 209), a new LXC, or another host?
- **D4 Collectors and access.** Which read-only tokens are you willing to create: Proxmox API, router/DHCP
  (which router?), HA (could reuse a separate read-only HA token)?
- **D5 Outputs.** Web page, email digest, HA sensors/notifications: which ones for the MVP?
- **D6 Audience.** Just your homelab, or a product others could run later (affects packaging and polish)?
- **D7 Name.** Keep "Scavenger"?
