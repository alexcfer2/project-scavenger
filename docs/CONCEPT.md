# Scavenger — concept v0.2 (draft, 2026-12-06)

Status: **concept**, decisions D1–D9 recorded (section 8). Next: Phase 0 ([STACK-DECISION.md](STACK-DECISION.md) §4).

## 1. What it is

**Positioning (founder, 2026-12-06):** a *network topology management tool* for **homelab hobbyists**, so they
can confidently **understand, manage and document** their own network, for **safer homelabs**.

An open-source, self-hosted tool that **discovers** a homelab network, draws its **actual topology**
automatically, lets you design the **target topology** you want, and shows the **gaps** between the two.

- What is at 192.168.1.x, and what is it (VM, container, phone, IoT plug)?
- Which Proxmox guest runs which service, on which ports?
- What appeared, disappeared or changed since the last scan?
- Does the network look like I designed it? What's missing, unexpected, or in the wrong place?

Prior art and why this is worth building: [LANDSCAPE.md](LANDSCAPE.md). In short: auto-topology exists
(Scanopy); open-source, homelab-sized target-vs-actual gap analysis doesn't seem to.

## 2. Principles

1. **Read-only.** Scavenger never changes a device, service or config. It only looks.
2. **Configurable scope.** Subnets, schedule, methods and port lists are all config. Default for this lab: all
   subnets, active probing every hour (D2).
3. **Explicit access.** Works with zero credentials; each read-only credential unlocks documented extra facts
   ([ACCESS.md](ACCESS.md)). The UI shows which facts came from which source and what a missing credential hides.
4. **Explainable.** Every fact records its source and time ("ARP sweep, 2026-12-06 10:14").
5. **Simulated lab for development and tests**, real network for the running instance.
6. **No secrets in the repo**; credentials encrypted at rest.

## 3. Discovery

Collectors are plug-ins, each with a tier and a credential requirement:

| Tier | Examples | Credentials |
|---|---|---|
| 0 Simulated | Fixture lab for tests and demos | — |
| 1 Passive | ARP table, mDNS/SSDP/DHCP listening | none |
| 2 Active | ARP/ICMP/TCP sweeps, port list, banners, traceroute | none |
| 3 Integrations | Proxmox, router, switches (SNMP/LLDP), Wi-Fi controller, Docker, HA, DNS, NAS, SSH | read-only, per source |

Full matrix of what each gives and why: [ACCESS.md](ACCESS.md). Out of scope: vulnerability scanning,
OS fingerprinting, credential guessing.

## 4. Model: actual and target

Both topologies use **one data model**, so they can be compared:

- **Nodes:** site, subnet/VLAN, network device (router, switch, AP), host (physical), guest (VM/LXC),
  container, endpoint (phone, IoT), service (port + protocol + name).
- **Edges:** `contains` (host → guest → container → service), `connected_to` (device ↔ switch port / AP),
  `member_of` (node → VLAN/subnet), `routes` (subnet ↔ subnet via router), `depends_on` (service → service).
- **Identity / matching:** MAC, hostname, IP, Proxmox VMID, serial, user label, with confidence scores.

**Actual** = merged collector output, rebuilt every scan, with history.
**Target** = designed by the user: drawn on the canvas, or started by "adopt actual as target" and then edited.

## 5. Gap analysis

Each scan compares actual to target and lists gaps:

| Gap | Example |
|---|---|
| Missing | Target says backup NAS on VLAN 20; not seen |
| Unexpected | Unknown device on the IoT VLAN; open port 23 on a host |
| Misplaced | Camera on the main LAN instead of the IoT VLAN; VM on the wrong Proxmox node |
| Mismatch | Expected IP/hostname/port differs; service down |
| Unknown (blind spot) | Can't verify switch port because no SNMP credential: says which credential would fix it |

Gaps can be accepted (update target), ignored (with reason), or left open. Later: change digest by email,
webhook, HA sensor.

## 6. Shape

- **Deployment:** Docker container (Compose) in a Proxmox LXC (`nesting=1`), host networking + `NET_RAW`.
  Optional probe mode of the same image for other VLANs.
- **Stack (proposed, D9):** Python backend (FastAPI), scheduler, SQLite by default (Postgres optional);
  web UI with a graph canvas (e.g. Cytoscape.js or React Flow) for both auto-layout and target editing.
- **Config:** one YAML file + UI settings: subnets, schedules, port lists, collectors, credentials.
- **API:** JSON API for everything the UI does; export as JSON/Mermaid; later NetBox/Diode export.

## 7. MVP plan

1. **M1 Model + simulated lab:** data model, fixture lab mirroring this homelab's shape, merger, tests.
2. **M2 Discovery:** tier 1–2 collectors (ARP, ping/TCP sweeps, ports, banners, mDNS, rDNS) + Proxmox collector;
   hourly scheduler; Docker image.
3. **M3 Actual topology page:** auto-laid-out graph, inventory table, per-fact source, scan history.
4. **M4 Target topology:** "adopt actual as target", edit on the canvas, save versions.
5. **M5 Gaps:** comparison engine + gap list + gap highlighting on the graph.

After MVP: router/SNMP/Docker/HA collectors, VLAN probes, notifications, NetBox export.

## 8. Decisions

| # | Decision | Answer (2026-12-06) |
|---|---|---|
| D1 | Relation to AI-BOS | Own project for now (AI-BOS waits on infrastructure) |
| D2 | Active probing | Yes, all subnets, every hour; everything configurable in the product |
| D3 | Where it runs | Docker container in an LXC |
| D4 | Credentials | All relevant read-only tokens for a homelab; keep clear docs of what needs a token and why ([ACCESS.md](ACCESS.md)) |
| D5 | MVP outputs | Web page with auto-created topology, then target-topology design and gap identification |
| D6 | Audience | Open-source product |
| D7 | Name | Scavenger, for now |
| D8 | Licence | AGPL-3.0 + DCO sign-off (approved 2026-12-06). Collector SDK licence revisited when the SDK is published |
| D9 | Stack | Approved 2026-12-06 after ChatGPT + Gemini reviews: [STACK-DECISION.md](STACK-DECISION.md), incl. lean Phase 0 |
| D11 | Look and frontend | Razão look and feel adopted (2026-12-06): [DESIGN-LANGUAGE.md](DESIGN-LANGUAGE.md). **Open**: Svelte + Svelte Flow (shared with Razão) instead of React + React Flow? |
| D12 | Learning across homelabs | **Proposed** as a pillar, phased (local → git signatures → opt-in service): [COMMUNITY-LEARNING.md](COMMUNITY-LEARNING.md) |
| D10 | LXC | Existing LXC with Docker, deployed by the user with [deploy/docker-compose.yml](../deploy/docker-compose.yml). Which LXC: open |
