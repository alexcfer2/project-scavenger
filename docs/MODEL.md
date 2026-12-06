# Scavenger — core model (P0.2, draft v0.1, 2026-12-06)

The foundation everything else builds on: how Scavenger turns what it observes into what it believes, how it
draws the network, how it knows what it *can't* see, and how it compares reality with the user's design.
Covers the reviewers' S9–S13 and S16 ([STACK-DECISION.md](STACK-DECISION.md) §2). The first-run experience
([CONCEPT.md](CONCEPT.md) §2) is the test: every part must help produce a map, a few honest insights, and
sensible next steps with zero configuration.

```
 collectors ──▶ 1 Observations ──▶ 2 Identity ──▶ 3 Graph (actual) ──▶ 6 Insights + next steps
                     │                                 │      ▲
                     └──────────▶ 4 Coverage ──────────┘      │
                                                       5 Target ──▶ Findings (gaps)
```

## 1. Observations: what a collector said

A collector never writes the database and never decides identity. It emits **observations**:

| Field | Meaning |
|---|---|
| `collector`, `collector_version` | Who said it |
| `probe` | Which instance or remote probe (default `local`) |
| `run` | Which scan run (for coverage) |
| `observed_at` | When |
| `scope` | Where it is true: the network segment or integration it came from (IPs are only meaningful within a scope) |
| `subject` | Identifiers the collector saw for the thing it's describing, e.g. `{mac, ipv4}` or `{proxmox_vmid, cluster}` |
| `kind` | What was observed (table below) |
| `data` | Typed payload for that kind |
| `confidence` | 0–1, the collector's own certainty (e.g. a guessed service name is lower than an API fact) |

Kinds (v1): `host_seen`, `address`, `interface`, `name` (DNS/mDNS/DHCP/NetBIOS name and its source),
`port_open`, `service` (identified service on a port), `mdns_service`, `ssdp_device`, `dhcp_fingerprint`,
`http_info`, `guest` (VM/LXC on a hypervisor), `container`, `link` (physical/L2 neighbour), `vlan_member`,
`route`, `scan_coverage` (see §4).

**Storage: intervals, not repeats.** An observation that repeats an existing fact only extends it.
Each fact is stored once as an interval: `(subject, kind, value) → first_seen, last_seen, times_seen, sources`.
A change (new value) closes the old interval and opens a new one. Raw observations are kept for a short
window (default 14 days) for debugging and explanation, then compacted. This keeps a year of hourly scans of
500 devices to thousands of rows of change, not tens of millions of repeats.

Conflicting observations are kept side by side; the graph layer decides which to believe and shows why.

## 2. Identity: what we believe exists

**Stable internal IDs.** Every entity has a UUID that never changes. External identifiers are evidence
attached to it, each with a scope, a validity interval and a strength:

| Strength | Identifiers | Notes |
|---|---|---|
| Authoritative | Proxmox VMID + cluster, container ID + host, hardware serial, integration's own ID | Scoped: a VMID means nothing outside its cluster |
| Strong | Globally administered MAC (on an interface) | A **locally administered** MAC (randomised phones, many VMs/containers) is only *medium* |
| Medium | DHCP client ID, hostname + segment, mDNS instance name, randomised MAC | Can be shared or change |
| Weak | IP address | **Never an identity on its own**: DHCP reuses addresses, ranges overlap across sites |

**Matching, per observation:**
1. Authoritative identifier matches one entity → that entity.
2. Strong identifier matches one entity → that entity.
3. Several medium/weak identifiers agree on one entity, nothing contradicts → that entity (with confidence).
4. Candidates disagree → mark **ambiguous**, attach to neither, ask the user if it matters.
5. No match → new **provisional** entity; it becomes firm when seen again or confirmed.

**Users have the last word:** merge, split, "this is the same device", "these are different". Every
decision is recorded (who/what, when, why) and reversible. Automatic merges on weak evidence never happen.

**Devices are not interfaces.** A MAC belongs to an *interface*; a device has one or more interfaces. This keeps a
server with three NICs as one node, and stops unrelated virtual interfaces merging into one "device".
*M1 implementation note:* interfaces are stored as identifiers and facts on the device; they become separate
entities when physical links (LLDP/switch tables) arrive, which is when port-to-port edges need them. An
authoritative source (e.g. Proxmox listing a node's NICs) merges the per-MAC devices into one.

## 3. The graph: the actual network

A **typed, directed multigraph** stored in ordinary tables. The site → network → device → guest → service
tree seen in the UI is a *view* derived from it, not the model.

**Entity types:** `site`, `network` (an L2 segment or VLAN), `subnet`, `device` (physical box), `interface`,
`guest` (VM or LXC), `container`, `service` (something listening: port + protocol + identity).

**Relationship types:**

| Type | From → to | Example |
|---|---|---|
| `HAS_INTERFACE` | device/guest/container → interface | NAS has eth0, eth1 |
| `ATTACHED_TO` | interface → network | eth0 on the main LAN |
| `ADDRESS_IN` | interface → subnet (with the address) | 192.168.1.20 in 192.168.0.0/22 |
| `HOSTS` | device → guest, guest/device → container | Proxmox host runs CT 301 |
| `EXPOSES` | device/guest/container → service | Home Assistant on 8123 |
| `CONNECTED_TO` | interface ↔ interface | switch port 7 ↔ server eth0 (from LLDP/FDB) |
| `ROUTES` | device → subnet | router serves three subnets |
| `DEPENDS_ON` | service → service | user-declared, later inferred |

Relationships carry the same provenance and intervals as facts, so "since when" and "according to whom" work
for links too.

**Classification.** Each device/guest/container has a **category** (router, switch, access point, hypervisor,
NAS, computer, phone, tablet, TV/media, camera, smart plug/switch, sensor/hub, printer, game console,
IoT-unknown, unknown) with a confidence and a reason: user label > integration fact > signature match
(local, then community catalogue) > heuristic (OUI vendor + ports + mDNS types). Category drives insights,
next steps and community statistics.

**Network roles.** Each network gets a role: `main`, `iot`, `guest`, `servers`, `management`, `dmz`,
`unknown`. Scavenger suggests one from what lives there; the user confirms. Roles make insights and target
rules readable ("cameras on main").

## 4. Coverage: what Scavenger can and can't see

Honesty about blind spots is a product feature, and it prevents false alarms. For every **scope** (a network
segment, an integration) and **method** (ARP sweep, ping, TCP ports, mDNS, Proxmox API, SNMP…):

| Field | Meaning |
|---|---|
| `status` | `ok`, `partial`, `failed`, `not_configured`, `unauthorized`, `not_possible` (e.g. ARP across a router) |
| `last_attempt`, `last_success` | Freshness |
| `establishes` | Which properties this method can prove: presence, MAC, open ports, guest placement, physical link… |

**Presence of an entity** follows from coverage, not from silence:

| State | Rule |
|---|---|
| `present` | Seen in the latest successful run that covers it |
| `absent` | Not seen in N consecutive successful covering runs (default 3) |
| `stale` | Last seen longer ago than its freshness window, and no recent successful covering run |
| `unknown` | Never covered by a method that could prove presence |

A failed or partial scan never makes anything absent. Properties the user cares about but no configured
method can establish (e.g. switch port without SNMP) are **blind spots**, and each blind spot names the next
step that would remove it. That is where "Next steps" cards come from.

## 5. Target: what the user wants

The target is **not a frozen copy** of the actual graph. It is a versioned set of:

- **Expected entities**, usually adopted from actual (linked by entity ID) and then edited: "this NAS exists",
  "this VM may run on host A or host B", "this device is intentionally offline".
- **Rules** (selector + expectation), readable as sentences:
  - "Cameras are on the IoT network." `{category: camera} → network_role = iot`
  - "Nothing on the IoT network exposes SSH." `{network_role: iot} → not exposes ssh`
  - "Servers have static addresses." `{category: [nas, hypervisor]} → address = static`
  - "The guest network has no unknown devices older than a day."
- **Allowances**: "the guest network may contain unmanaged devices".

Built-in **rule templates** (from curated recommendations, later the community) make most targets one click:
"Use recommended rules for cameras".

**Evaluation** produces **findings**, each with the rule or expected entity, the actual entities, the evidence and
the coverage it relied on:

`compliant` · `missing` · `unexpected` · `misplaced` · `mismatched` · `unknown` · `stale` · `ambiguous` · `ignored`

`missing` requires coverage that could have seen it (§4); otherwise the finding is `unknown`, with the next step.
Day-30 workflow: new actual entities show as `unexpected` with "Add to my design" / "Ignore" / "Investigate",
keeping existing annotations and layout untouched.

Layout (node positions) is stored separately from the target and the graph, per view.

## 6. Insights and next steps (the first-run engine)

**Insights** are produced by rules over the graph, coverage and findings:

| Field | Meaning |
|---|---|
| `rule` | Which rule fired (versioned) |
| `level` | `info` · `worth_a_look` · `action` (red is reserved for `action`) |
| `title`, `explanation` | One plain sentence, plus "why it matters" |
| `entities`, `evidence` | What it's about and the observations behind it |
| `next_step` | Optional suggestion that resolves or improves it |

First-run rules are chosen for value with zero credentials, e.g.: device count and unidentified devices;
new devices since the last scan; management pages reachable without HTTPS; cameras or IoT devices on the
same network as computers; services exposing legacy protocols (telnet, FTP, SMBv1 port signals); duplicate or
conflicting addresses. Ranked so the first screen shows 3–5, the most useful first.

**Next steps** are ranked suggestions: `title`, `value` ("see which VMs run where"), `effort_minutes`,
`action` (label devices, connect integration, design target), and which blind spots it removes. Ranked by
value per minute; one is highlighted.

## 7. Device signatures (local learning, community later)

A **signature** summarises how a kind of device looks on the network, without identifying any particular one:
MAC OUI (first 3 bytes), sorted open-port set, mDNS service types, SSDP model string, DHCP parameter-request
list and vendor class, HTTP `Server` token. When a user labels a device, its signature is stored with that
category locally; similar unlabelled devices are then classified with a confidence. The same format is used
for the community catalogue ([COMMUNITY.md](COMMUNITY.md)).

## 8. History and retention

- Fact and relationship intervals: kept (they're small); "what changed" = intervals opened or closed in a window.
- Raw observations: 14 days, then compacted (configurable).
- Scan runs and coverage: 90 days in detail, then daily summaries.
- Target versions and findings: kept.
- Backup: one SQLite file via the SQLite backup API; export of inventory, topology and target as JSON.

## 9. What is public schema

The [`schema/`](../schema/) folder (Apache-2.0) holds the versioned, language-neutral contracts:

| Schema | Used by |
|---|---|
| `observation` | Collectors (plug-in SDK), remote probes, external collectors |
| `device-signature` | Local learning, community catalogue |
| `lab-profile` | Opt-in community statistics |

Each carries `schema_version`; additions are backward-compatible minors, breaking changes a new major.
Internal tables (entities, intervals, findings) are not public schema and may change with migrations.

## 10. Open questions

1. Default freshness windows per category (phones come and go; servers shouldn't).
2. N for `absent` (proposed 3 runs) and whether it varies by category.
3. How far insight rules go before they feel like vulnerability scanning (non-goal); proposed line: only
   observations Scavenger already makes for discovery, no probing for weaknesses.
4. Whether `application` (a group of services) is an entity in v1 or a tag.
