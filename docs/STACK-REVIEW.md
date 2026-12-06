# Scavenger — technology stack: request for review

*Draft 2026-12-06. Written so it can be read on its own by an outside reviewer (ChatGPT, Gemini, a person).*

## How to answer

You are reviewing the stack for a new open-source project before any code is written. Please:

1. For each decision S1–S8 below, say **agree / disagree / agree with changes**, and why (2–5 sentences).
2. Name any risk or requirement we have missed.
3. If you would choose a different stack overall, describe it in one paragraph and say what it does better.
4. Flag anything you are unsure about rather than guessing (library maturity, licences, performance numbers).

## 1. The product

**Scavenger** is a self-hosted, open-source tool for homelabs and small networks. It:

1. **Discovers** what's on the network: ARP/ICMP/TCP sweeps, port checks, banners, mDNS/SSDP/DHCP listening,
   reverse DNS, traceroute; plus optional **read-only** integrations (Proxmox API, router APIs such as
   OPNsense/pfSense/OpenWrt/MikroTik/UniFi, SNMP/LLDP on switches, Docker via socket proxy, Home Assistant,
   Pi-hole/AdGuard, NAS APIs, SSH with fixed read-only commands).
2. Builds the **actual topology** automatically: a graph of subnets/VLANs, network devices, hosts, VMs/containers,
   endpoints and services, with history and the source of every fact.
3. Lets the user **design a target topology** on a canvas (often starting from "adopt actual as target").
4. Shows **gaps** between target and actual: missing, unexpected, misplaced, mismatched, and blind spots
   (things it can't verify without a given credential).

It never changes anything on the network. Default schedule: active sweep of all configured subnets hourly;
passive listening continuously. Everything is configurable.

## 2. Requirements and constraints

- **Deployment:** one Docker container (Compose), typically inside a Proxmox LXC or on a Raspberry Pi / small
  VM. Must run with `network_mode: host` and `NET_RAW`/`NET_ADMIN` (raw sockets for ARP, multicast listening).
  Images for **amd64 and arm64**.
- **Footprint:** comfortable in **512 MB RAM, 1 core** for a home network (≈ 50–500 devices, a few /24 subnets).
  Should cope with a /16 sweep without falling over (slow is fine).
- **Optional probe mode:** the same image running on another VLAN, reporting to the main instance over HTTPS.
- **Data:** a few thousand nodes/edges, history of scans (months), versions of the target design. Single user
  or a few users per instance.
- **UI:** interactive graph with good automatic layout (hierarchical: site → subnet → host → guest → service),
  manual editing for the target, diff highlighting, plus tables/search. Must stay usable at ~500 nodes.
- **Extensibility:** third parties should be able to add collectors (new router, new NAS) easily. This is the
  main way the project grows.
- **Security:** credentials encrypted at rest; read-only by design; authentication on the web UI; no telemetry.
- **Contributors:** the homelab community. A language many self-hosters can read and patch matters.
- **Maintainer reality:** small team, much of the code written with AI coding agents; boring, well-documented
  technology preferred over novel.
- **Licence:** open source (AGPL-3.0 likely); dependencies must be compatible.

## 3. Decisions to review (with our current proposal)

### S1 Backend language — proposal: **Python 3.12+**
- For: best library coverage for this domain (scapy for ARP/raw packets, pysnmp, zeroconf, proxmoxer, httpx,
  asyncssh); most homelab users can read it; fast to develop.
- Against: memory use and container size; raw-packet performance; packaging is less tidy than a single binary.
- Alternatives considered: **Go** (single static binary, great concurrency, gopacket/gosnmp, low RAM);
  **Rust** (performance and safety, slower to develop, fewer contributors); **TypeScript/Node** (one language
  for front and back; weaker networking libraries).

### S2 Web framework / API — proposal: **FastAPI** (async), JSON API used by the UI, OpenAPI docs generated
- Alternatives: Django (+ admin, ORM, auth built in, heavier); Litestar; Go's net/http if S1 = Go.

### S3 Database — proposal: **SQLite** (WAL mode) by default, **PostgreSQL** optional, via SQLAlchemy 2 + Alembic
- Graph stored relationally (nodes, edges, facts with source + timestamp, scan runs, target versions).
- Alternatives: Postgres only (simpler code path, heavier deployment); a graph DB (Neo4j/Memgraph) — rejected
  as too heavy for the footprint.

### S4 Scanning engine — proposal: **in-process asyncio scanners** (scapy for ARP, raw ICMP, async TCP connect),
rate-limited; optionally call **nmap** if present for extra port detail
- Question: write our own sweeps, or wrap nmap/masscan/arp-scan as subprocesses? (Licences: nmap's licence
  has restrictions on redistribution; check.)

### S5 Scheduler / jobs — proposal: **in-process scheduler** (APScheduler or a small asyncio loop), one
process, jobs persisted in the DB
- Alternatives: separate worker + queue (Celery/RQ/Redis) — rejected for footprint unless needed.

### S6 Frontend — proposal: **React + TypeScript + Vite**, graph canvas with **React Flow** (editing) and
**ELK.js** (automatic hierarchical layout); built into static files served by the backend
- Alternatives: **Svelte + Svelte Flow** (lighter, fewer contributors); **Cytoscape.js** (strong layouts and
  large graphs, less natural for editing); server-rendered **HTMX** + a graph library (simpler, less interactive).

### S7 Collector plug-in model — proposal: **Python entry-point plug-ins** with a small typed SDK
(`Collector.collect() -> list[Fact]`), each declaring tier, credential type and what facts it can produce
- Alternative: **out-of-process collectors** in any language speaking JSON over stdin/stdout or HTTP
  (language-neutral, isolates crashes and credentials, more overhead). Possibly both: in-process SDK plus an
  "external command" collector.

### S8 Packaging and quality — proposal: multi-arch Docker image (python:slim base), Compose file, GitHub/Forgejo
CI with ruff + mypy + pytest + Playwright smoke test; a **simulated lab** (fixture network) used for tests and
the demo mode
- Question: is a distroless or Alpine base worth it given scapy's native dependencies?

## 4. Specific questions for the reviewer

1. Python vs Go for this product, considering footprint, raw networking, plug-in authors and AI-assisted
   development. Which would you pick and why?
2. React Flow + ELK.js vs Cytoscape.js for a graph that is both auto-laid-out (actual) and hand-edited (target)
   at ~500 nodes?
3. Should the gap-analysis engine compare graphs node-by-node with identity matching (MAC, hostname, serial,
   VMID, label, with confidence), or is there a known algorithm/library better suited to this?
4. Should we build our own sweeps or wrap nmap/arp-scan? Any licence traps for an AGPL project?
5. What existing open-source projects should we integrate with or learn from (e.g. Scanopy, NetBox + Diode,
   NetAlertX, Netdisco, LibreNMS), and does that change the stack?
6. Anything in this stack that will hurt in year two (migrations, plug-in API stability, performance)?
