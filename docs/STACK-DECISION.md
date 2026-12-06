# Scavenger — stack decision (D9), 2026-12-06

Status: **approved 2026-12-06.** Built from the request ([STACK-REVIEW.md](STACK-REVIEW.md)) and two
independent reviews: [ChatGPT](reviews/2026-12-06-chatgpt-stack.md), [Gemini](reviews/2026-12-06-gemini-stack.md).

## 1. Where the reviews agree (adopt)

Both reviewers accept the proposed stack with changes. Neither recommends a different language or framework.

| # | Decision | Final choice | Changes from the proposal |
|---|---|---|---|
| S1 | Language | **Python 3.12+** (CI also on 3.13) | `uv` + `pyproject.toml`; optional dependency groups per integration; collectors loaded lazily; memory measured, not assumed |
| S2 | API | **FastAPI + Pydantic**, single worker | Same origin for UI and API; TS types generated from OpenAPI; SSE for scan progress; core logic independent of FastAPI; API versioned separately |
| S3 | Database | **SQLite (WAL) only** for v1, SQLAlchemy 2 + Alembic | Postgres **deferred**, not optional. One writer queue with batched transactions. History stored as change intervals (first/last seen, value hash), not repeated rows; retention from day one; backup via SQLite backup API |
| S4 | Scanning | **Own sweeps**: async TCP connect; ARP/ICMP via raw sockets in a small privileged helper process; **no scapy** (P0.3: +40–56 MB for nothing needed) | Bounded queues, rate and concurrency limits, cancellation, exclusion lists. Host discovery separate from service probing. Gentle defaults for IoT. **nmap optional, user-supplied, never bundled** (NPSL licence) |
| S5 | Scheduler | **In-process**, own small job table (pending/running/done/failed/cancelled/interrupted) | No overlapping scans, restart recovery, jitter. Passive listeners are long-running services, not jobs, with a 30–60 s debounce buffer before writing |
| S6 | Frontend | **Svelte 5 + Vite 6 + Svelte Flow** in plain JavaScript like Razão (changed from React + TypeScript 2026-12-06, D11). M3 lays devices out as a grid inside their network; ELK.js returns when multi-network graphs need automatic layout | ELK in a Web Worker; collapsed groups by default; services on demand; manual positions stored separately from topology; separate views (physical, logical, hosting, dependencies); undo/redo; table views |
| S7 | Collectors | **Python entry points, versioned Pydantic observation schema, async streaming** (`collect(ctx) -> AsyncIterator[Observation]`) + manifest | Collectors never touch the DB or resolve identity. Plug-ins are trusted code. JSON-lines external runner later, using the same schema |
| S8 | Packaging | **python:3.12-slim (Debian)**, multi-stage, amd64 + arm64 | Plus netns/veth integration tests (real virtual networks), migration tests, licence + container scans, resource benchmarks |

## 2. New requirements both reviews raised (adopt)

1. **Four layers:** observation (what a collector said) → entity (what we believe exists) → actual topology →
   target topology. Conflicting observations are kept, not overwritten.
2. **Identity resolution** is its own tested module: stable internal IDs, external IDs (MAC, VMID, serial,
   hostname, IP) as scoped, timestamped evidence; strong-ID waterfall then weighted matching; ambiguity is shown;
   manual merge/split; no irreversible merges on weak evidence. Interfaces are separate from devices.
3. **Typed graph, not a tree.** The site → subnet → host → guest → service view is derived from it.
4. **Coverage model.** For each scope: which methods ran, succeeded, or lack credentials, and how fresh. A device
   is "missing" only if recent successful coverage supports it; otherwise "unknown" or "stale".
5. **Target = entities + constraints** ("must be on IoT VLAN", "must not expose SSH", "may be on either host").
   Selective adoption of new actual nodes without losing annotations or layout.
6. **States:** compliant, missing, unexpected, misplaced, mismatched, unknown, stale, ambiguous, ignored.
   "Changed since last scan" is separate from target compliance.
7. **Least privilege.** `NET_RAW` only by default (`NET_ADMIN` only if a method proves it needs it). Profiles:
   unprivileged / local discovery / remote probe. Later: a small privileged capture helper.
8. **Security:** scanned devices are untrusted input (XSS via names, malicious banners, SSRF via integration
   URLs). Credentials with authenticated encryption, master key outside the DB. Docker only via a restricted
   socket proxy.
9. **Remote probes** designed into the schema now (probe ID, scope on every observation, per-probe revocable
   token, buffering, idempotent retry); built later.
10. **IPv6 and overlapping ranges:** an IP is never an identity; IPv6 via NDP/router data, not sweeps.
11. **Non-goals:** not monitoring, vulnerability scanning, config management, IDS, enterprise IPAM or automation.

## 3. Where they differ, and my call

| Topic | ChatGPT | Gemini | Proposal |
|---|---|---|---|
| Collector return type | Stream (`AsyncIterator`) | `list[Fact]` is fine to start | **Stream.** Cheap to do now, painful to change later |
| External (non-Python) collectors | Later | Early | **Later** (after SDK v1); schema designed for it now |
| Before coding | Full Phase 0: 11 ADRs + 5 spikes | Lock the schema in v0.1 | **Lean Phase 0** (below): process sized for a homelab project |

## 4. Revised plan

**Phase 0 (lean, about one work session each).** Status 2026-12-06: P0.1 done (build: Scanopy too complex, D13); P0.2 drafted ([MODEL.md](MODEL.md) + [schema](../schema/)); P0.3 done ([results](../spikes/p0-3-resources/RESULTS.md): ~62 MB, no scapy, non-root with a capability-marked discovery helper); P0.4 done ([THREAT-MODEL.md](THREAT-MODEL.md)). **Phase 0 complete; next M1.**

- **P0.1 Scanopy check (build vs extend).** Run Scanopy in a lab container; compare against our
  differentiators (target design, gaps, coverage, provenance). Decide: build Scavenger, or contribute to Scanopy.
  This decides whether anything else happens.
- **P0.2 Core model ADR:** one document covering observation, identity, typed graph, target constraints,
  coverage, history retention (the reviewers' S9–S13, S16).
- **P0.3 Resource spike:** Python + selective scapy / raw sockets ARP sweep, memory under 512 MB, inside Docker
  in an LXC, with `NET_RAW` only.
- **P0.4 Threat model + non-goals:** short, in the repo (S14, S17, S18).

Then the MVP as planned: **M1** model + identity + reconciliation on the simulated lab (this is the reviewers'
spike B made real) → **M2** discovery → **M3** actual topology page (with the 500-node benchmark) → **M4**
target design → **M5** gaps with coverage.

## 5. Components (2026-12-06)

| Component | What | Repo | Licence |
|---|---|---|---|
| `app/` | Scavenger, the self-hosted product (Python/FastAPI + SQLite + Svelte) | this public repo | AGPL-3.0 |
| `schema/` | The contract between app and hub: lab profile, device signature, tips, notes (versioned JSON Schema) | this public repo | **Apache-2.0** (so any server, including a closed one, can implement it) |
| hub | Scavenger Community server | separate service, not in this repo | — |

The app talks to the hub only through the Apache-2.0 schema, and works fully without it.
Build order: `app/` first.
