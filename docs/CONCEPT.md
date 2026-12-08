# Scavenger — concept v0.3 (draft, 2026-12-06)

Status: **concept**, decisions D1–D13 recorded (section 9). Core model drafted: [MODEL.md](MODEL.md). Phase 0 complete; M1–M3 done: install, claim with the setup code, map with insights. Next: M4 next steps (naming devices, Proxmox).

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
(Scanopy), but aimed at IT teams and complex to use; nothing is as simple as Scavenger aims to be, and
homelab-sized target-vs-actual gap analysis doesn't seem to exist.

## 2. Experience: minimum steps, only value (founder, 2026-12-06)

The product image, in the founder's words: *install, create account, first run gives you a basic map with
already some insights. Then it tells you what next steps would be for extra detail, in an easy way. All very
Apple-like. Minimum steps and options. Just value-add information.*

**First run, in about five minutes:**

1. **Install:** one command (`docker compose up -d`). No config file to edit.
2. **Create account:** one screen (name, password).
3. **First scan starts by itself:** Scavenger detects its own network and scans it with methods that need no
   credentials. A progress view shows devices appearing.
4. **Your map, with a few insights:** the network drawn automatically, plus 3–5 plain-language insights, e.g.
   - "28 devices on your network. 4 we couldn't identify yet."
   - "Your router's admin page is reachable without HTTPS."
   - "2 cameras share the network with your computers."
   - "1 new device appeared since the last scan."
5. **Next steps, one at a time:** short cards, each with what you get and how long it takes:
   - "Name 4 unknown devices (2 min): get a complete inventory."
   - "Connect Proxmox (1 min): see which VMs and containers run where."
   - "Connect your router (2 min): see every VLAN and device, not just this network."
   - "Design how you want it (5 min): Scavenger will tell you when reality drifts."

**Rules that follow:**

- **Zero configuration to get value.** Every setting has a sensible default and is out of sight.
- **Insights, not data dumps.** Show what matters; raw data is one click deeper, never the first thing.
- **Every next step states its value and effort** before asking for anything (especially credentials).
- **One thing at a time.** No dashboards of 20 widgets, no settings pages up front.
- **Every screen passes the test: would a newcomer know what to do next?**

## 3. Principles

1. **Read-only.** Scavenger never changes a device, service or config. It only looks.
2. **Zero config, configurable underneath.** Defaults work out of the box (own network, hourly, gentle
   methods); subnets, schedule, methods and port lists can be changed, but nobody has to (D2).
3. **Explicit access.** Works with zero credentials; each read-only credential unlocks documented extra facts
   ([ACCESS.md](ACCESS.md)). The UI shows which facts came from which source and what a missing credential hides.
4. **Explainable.** Every fact records its source and time ("ARP sweep, 2026-12-06 10:14").
5. **Simulated lab for development and tests**, real network for the running instance.
6. **No secrets in the repo**; credentials encrypted at rest.

## 4. Discovery

Collectors are plug-ins, each with a tier and a credential requirement:

| Tier | Examples | Credentials |
|---|---|---|
| 0 Simulated | Fixture lab for tests and demos | — |
| 1 Passive | ARP table, mDNS/SSDP/DHCP listening | none |
| 2 Active | ARP/ICMP/TCP sweeps, port list, banners, traceroute | none |
| 3 Integrations | Proxmox, router, switches (SNMP/LLDP), Wi-Fi controller, Docker, HA, DNS, NAS, SSH | read-only, per source |

Full matrix of what each gives and why: [ACCESS.md](ACCESS.md). Out of scope: vulnerability scanning,
OS fingerprinting, credential guessing.

## 5. Model: actual and target

Both topologies use **one data model**, so they can be compared:

- **Nodes:** site, subnet/VLAN, network device (router, switch, AP), host (physical), guest (VM/LXC),
  container, endpoint (phone, IoT), service (port + protocol + name).
- **Edges:** `contains` (host → guest → container → service), `connected_to` (device ↔ switch port / AP),
  `member_of` (node → VLAN/subnet), `routes` (subnet ↔ subnet via router), `depends_on` (service → service).
- **Identity / matching:** MAC, hostname, IP, Proxmox VMID, serial, user label, with confidence scores.

**Actual** = merged collector output, rebuilt every scan, with history.
**Target** = designed by the user: drawn on the canvas, or started by "adopt actual as target" and then edited.

## 6. Gap analysis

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

## 7. Shape

- **Deployment:** one Docker Compose file (in a Proxmox LXC, VM or Pi), host networking + `NET_RAW`.
- **Stack (D9, D11):** Python/FastAPI, SQLite, Svelte + Svelte Flow; see [STACK-DECISION.md](STACK-DECISION.md).
- **Config:** UI first; a YAML file exists for those who want it.
- **API:** JSON API for everything the UI does; export as JSON/Mermaid; later NetBox export.

## 8. MVP plan (revised around the first run)

1. **M1 Model + simulated lab:** observations, identity, typed graph, coverage; fixture lab; tests. *Done 2026-12-06 (20 tests).*
2. **M2 Zero-config discovery:** detect own network; ARP/ping/TCP sweeps, mDNS, rDNS; hourly scheduler;
   Docker image. *Done 2026-12-06: first real scan found and recognised 14 of 16 devices.*
3. **M3 First run:** install → account → automatic first scan → map + insights engine (3–5 insights). *Done 2026-12-06.*
4. **M4 Next steps:** guided cards; naming unknown devices; Proxmox connection as the first integration.
5. **M5 Target and gaps:** "design how you want it" from the current map; gaps with coverage.

After MVP: router/SNMP/Docker/HA integrations, notifications, community features.

## 9. Decisions

| # | Decision | Answer (2026-12-06) |
|---|---|---|
| D1 | Relation to AI-BOS | Own project for now (AI-BOS waits on infrastructure) |
| D2 | Active probing | Yes, all subnets, every hour; everything configurable in the product |
| D3 | Where it runs | Docker container in an LXC |
| D4 | Credentials | All relevant read-only tokens for a homelab; keep clear docs of what needs a token and why ([ACCESS.md](ACCESS.md)) |
| D5 | MVP outputs | Web page with auto-created topology, then target-topology design and gap identification |
| D6 | Audience | Open-source product |
| D7 | Name | Scavenger, for now |
| D8 | Licence | AGPL-3.0 (app), Apache-2.0 (schema). Contributions under a CLA (2026-12-06, replaces DCO) so contributions may also be used in the owner's other services |
| D9 | Stack | Approved 2026-12-06 after ChatGPT + Gemini reviews: [STACK-DECISION.md](STACK-DECISION.md), incl. lean Phase 0 |
| D10 | Where it runs (dev) | Dedicated Proxmox LXC with Docker, created by the founder 2026-12-06. Delivered as `compose.yaml` (founder, 2026-12-06) |
| D11 | Look and frontend | Razão look and feel (2026-12-06): [DESIGN-LANGUAGE.md](DESIGN-LANGUAGE.md). Frontend **Svelte + Svelte Flow** + ELK.js (2026-12-06), replacing React + React Flow, to share components with Razão |
| D12 | Community | Third pillar; opt-in community features through a central server (separate service): [COMMUNITY.md](COMMUNITY.md) |
| D13 | Experience | Apple-like first run: install, account, automatic map with insights, then guided next steps; minimum steps and options (2026-12-06). Scanopy judged too complex for this audience: build Scavenger (P0.1 done) |
| D14 | Network safety | Scavenger must work safely on a normal homelab with an IDS (e.g. CrowdSec) at default settings, with **no allowlist required** (2026-12-06, after a ban in testing). Anything scan-like is opt-in: [NETWORK-SAFETY.md](NETWORK-SAFETY.md) |
| D15 | Feedback | **Proposed** (2026-12-06): a Send feedback form that the Scavenger server forwards to a public Echo instance, only when the user presses Send. Needs a public Echo first |
| D16 | Remote access | Tailscale through its own API, opt-in, read-only credentials only (2026-12-07). Not through OPNsense's plugin: its one privilege also allows changing Tailscale |
| D17 | Public addresses | Cloudflare Tunnels on the internet side of the map as "public doors"; protection is never overstated; the design records what's meant to be public (2026-12-07) |
| D18 | Updates | Shows its version and compares it with GitHub when asked, or daily if switched on (off by default: Scavenger doesn't contact the internet on its own). Never updates itself (2026-12-07) |
| D19 | Drawing board | The design is edited by hand on a canvas: add things Scavenger can't see (a switch), draw empty networks/VLANs, drag devices between them, connect and remove. Saved as one design version. Drawn cables are recorded, not checked (2026-12-07) |
| D20 | Wi-Fi | Without a Wi-Fi controller to ask: in a network whose one access point has a cable drawn, devices with no cable are assumed to be on its Wi-Fi, and labelled as assumed. Each Wi-Fi is its own box in the network (VLAN) it belongs to, so one access point can later feed several (2026-12-07) |
| D21 | More systems | Order: Docker, NAS (Synology first), then UniFi, WireGuard, pfSense and other routers, other hypervisors (2026-12-07) |
| D22 | Feedback | GitHub forms only, linked from the app (2026-12-08; settles D15) |
| D23 | Website | https://scavenger.brazuca.work: a homepage and a live demo, static files only (the real app on saved answers about a made-up home). Kept in its own private repository. Same look as the brazuca.work family's other sites (2026-12-08) |
| D24 | Home Assistant | An integration (in `custom_components`) that shows differences from the design, and alerts. Home Assistant reads Scavenger with a key that can read nothing else; Scavenger gets no access to Home Assistant. An add-on may follow (2026-12-08) |
