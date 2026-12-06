# Scavenger — Independent Technology Stack Review

*Received via the founder, 2026-12-06. Complete. Stored verbatim.*

**Reviewer:** ChatGPT  
**Date:** 2026-12-06  
**Status:** Independent architectural review — recommendations, not implementation instructions.

## 1. Executive assessment

The proposed technology stack is broadly appropriate for Scavenger's intended audience, deployment model, contributor community and maintainer capacity.

I recommend retaining most of the proposed stack, with changes primarily aimed at reducing initial complexity, improving security boundaries and ensuring that the underlying data model can accommodate increasingly sophisticated discovery mechanisms.

The most important architectural principle should be:

**Scavenger is an evidence-driven network inventory and topology reconciliation engine, not simply a network scanner with a graph interface.**

Discovery mechanisms will evolve, and individual technologies can be replaced. The evidence model, identity resolution, topology representation and reconciliation engine will be significantly harder to change once users and third-party collectors depend on them.

These deserve greater architectural attention than the individual scanning libraries.

## 2. Decision summary

| Decision | Verdict | Recommendation |
|---|---|---|
| S1 — Backend language | Agree | Python |
| S2 — Web framework | Agree | FastAPI |
| S3 — Database | Agree with changes | SQLite only initially |
| S4 — Scanning engine | Agree with changes | Native basic discovery, bounded execution, optional external tools |
| S5 — Scheduler | Agree with changes | Persistent scheduling and execution lifecycle |
| S6 — Frontend | Agree | React + TypeScript + React Flow + ELK.js, subject to benchmark |
| S7 — Collector plug-ins | Agree with changes | Versioned, streaming observation SDK |
| S8 — Packaging and quality | Agree with changes | Debian slim, simulated and real virtual network testing |

## 3. Detailed decision review

### S1 — Backend language: Python

**Verdict: Agree.**

Python provides the best overall balance between development speed, networking library availability, accessibility to contributors and AI-assisted maintenance. Go would likely offer a smaller runtime footprint and more predictable concurrency, but those advantages are not sufficient to outweigh Python's ecosystem for heterogeneous network integrations. The workload should predominantly be I/O-bound, provided that packet processing, concurrency and database writes are properly controlled. Retain Python, but avoid making Python-specific objects part of the permanent collector protocol.

Additional recommendations:

- Use `pyproject.toml` and `uv` for dependency management and reproducible builds.
- Select a supported Python version based on actual dependency compatibility.
- Use optional dependency groups for integrations with significant dependencies.
- Do not assume Python can meet the 512 MB requirement without benchmarking.
- Avoid loading every collector and its dependencies at startup.

### S2 — Web framework: FastAPI

**Verdict: Agree.**

FastAPI is appropriate for an API-first application with an interactive frontend and remote probes. Django's integrated authentication, administration and ORM are attractive, but much of its broader framework functionality is unnecessary for this product. FastAPI also provides a convenient foundation for documented APIs and generated TypeScript clients. However, authentication, authorization, session management and application lifecycle management must be explicitly designed rather than treated as incidental framework functionality.

Additional recommendations:

- Serve frontend and API from the same origin.
- Generate frontend API types from OpenAPI.
- Use Server-Sent Events for scan progress and status updates initially.
- Version the public API independently from the application version.
- Keep discovery and reconciliation business logic independent of FastAPI.
- Run a single application worker initially to prevent duplicate schedulers and listeners.

### S3 — Database: SQLite and PostgreSQL

**Verdict: Agree with changes.**

Use SQLite in WAL mode as the only officially supported database for the initial release. Supporting PostgreSQL immediately introduces additional testing, migration and operational complexity without addressing a demonstrated requirement. SQLAlchemy and Alembic remain reasonable choices, but PostgreSQL portability should be an architectural preference rather than an initial product commitment. A graph database is unnecessary for the expected network sizes.

The database design should distinguish:

- Immutable or append-oriented observations.
- Resolved network entities.
- Relationships between entities.
- Current materialized actual topology.
- Versioned target topology.
- Identity mappings and overrides.
- Scan executions and coverage.
- Reconciliation findings.

Important considerations:

- Use a controlled write path with batched transactions.
- Configure busy timeouts and WAL checkpoint behaviour.
- Store SQLite on a supported local filesystem, not an arbitrary NFS or SMB mount.
- Provide consistent backup and restore mechanisms using SQLite's backup facilities.
- Define retention and compaction policies before accumulating historical observations.
- Test migrations against realistic populated databases.

History is likely to be a much larger storage concern than the topology itself.

For example, 500 devices producing 20 observations each hour would generate approximately 87.6 million observations per year if every observation were retained individually.

Consider storing meaningful changes, observation intervals, first-seen/last-seen timestamps and periodic summaries rather than indefinitely duplicating unchanged facts.

### S4 — Scanning engine

**Verdict: Agree with changes.**

Implement a small set of native discovery mechanisms and use established libraries for packet construction and protocol parsing. Do not attempt to recreate Nmap's sophisticated fingerprinting, service detection or scanning capabilities. Scapy should be used selectively for packet-level functionality, while ordinary asynchronous sockets should handle TCP connections and other operations that do not require raw packets. Blocking or potentially unbounded collectors must not execute directly on the main application event loop.

Recommended initial approach:

| Capability | Implementation |
|---|---|
| ARP discovery | Scapy or appropriate native packet interface |
| IPv6 neighbour discovery | Dedicated NDP support |
| ICMP discovery | Bounded native implementation |
| TCP port discovery | Async TCP connections |
| Reverse DNS | Async resolver with timeouts |
| mDNS | Established Zeroconf library |
| SSDP | UDP multicast implementation |
| DHCP observations | Passive packet capture |
| SNMP | Established SNMP library |
| Traceroute | Optional, lower-priority discovery |
| Advanced fingerprinting | Optional external scanner integration |

The scanning engine should provide:

- Global and per-subnet concurrency limits.
- Packet-rate and connection-rate limits.
- Bounded work queues.
- Cancellation and timeouts.
- Scan exclusion lists.
- Incremental result persistence.
- Configurable scan profiles.
- Backoff when endpoints or integrations become unavailable.
- Prevention of overlapping scans against the same scope.

A /16 must not result in creating 65,536 simultaneous tasks or retaining all results in memory.

Treat host discovery and detailed service discovery as separate activities. Broad discovery should be relatively inexpensive, while deeper inspection should normally target known or responsive hosts.

Do not perform aggressive banner collection or extensive port scanning by default, particularly against IoT and embedded devices.

### S5 — Scheduler and jobs

**Verdict: Agree with changes.**

An in-process scheduler is appropriate, and introducing Redis, Celery or a distributed queue would be premature. However, scheduling and job execution should be treated as distinct responsibilities even when they run in the same process. APScheduler may be suitable, but its exact version, persistence semantics and recovery behaviour should be evaluated before adoption. Avoid building a general-purpose workflow engine.

The execution model should support:

- Pending, running, completed, failed, cancelled and interrupted states.
- Collector-specific execution timeouts.
- Job deduplication.
- Prevention of overlapping scans.
- Recovery after container restart.
- Partial scan results.
- Independent schedules for different collectors and scopes.
- Graceful shutdown.
- Randomized scheduling offsets to avoid simultaneous collector execution.

A scan that fails halfway through must not cause previously discovered devices to be classified as missing.

Keep passive listeners outside the periodic job abstraction. They are long-running services with their own lifecycle, health and restart behaviour.

### S6 — Frontend

**Verdict: Agree.**

React, TypeScript, Vite, React Flow and ELK.js are a sensible combination because target topology editing is a core product capability rather than a secondary visualization feature. Cytoscape.js would be particularly attractive for an analysis-oriented graph viewer, but React Flow is generally better aligned with interactive editing, custom nodes and connection handles. Nevertheless, acceptable performance at 500 nodes must be demonstrated with representative custom nodes, edge counts and nesting. Do not introduce two graph rendering engines unless benchmarking establishes a genuine need.

Recommended frontend architecture:

- A shared graph component for actual, target and reconciliation views.
- Separate presentation state from the underlying topology model.
- ELK layout calculations in a Web Worker.
- Persist manual positions separately from topology facts.
- Support collapsed subnets, hosts and guest groups.
- Show services on demand rather than rendering every port as a node.
- Provide filters by site, subnet, VLAN, device type and finding severity.
- Preserve manual target layout when actual topology changes.
- Support undo and redo in the target editor.
- Include table-based views for accessibility and large inventories.

The requirement should be usability with 500 visible nodes, not merely the ability to render 500 nodes.

Also distinguish between:

1. Physical connectivity.
2. Logical network connectivity.
3. Virtualization and hosting relationships.
4. Service dependencies.

These are different views of the same environment and should not necessarily be displayed simultaneously.

### S7 — Collector plug-in model

**Verdict: Agree with changes.**

Python entry points are appropriate for trusted, installed third-party collectors, but `Collector.collect() -> list[Fact]` is too restrictive as the permanent interface. Collectors should stream observations incrementally and communicate discovery scope, provenance, coverage and execution status. The contract must distinguish observations from resolved facts because collectors can be wrong, incomplete or contradictory. In-process plug-ins should be explicitly considered trusted executable code, not sandboxed extensions.

A conceptual interface could be:

```python
class Collector(Protocol):
    async def collect(
        self,
        context: CollectorContext,
    ) -> AsyncIterator[Observation]:
        ...
```

The collector manifest should declare:

- Collector identifier and version.
- SDK compatibility version.
- Supported execution modes.
- Configuration schema.
- Credential requirements.
- Required network capabilities.
- Supported observation types.
- Discovery scope.
- Default scheduling recommendations.
- Whether results are complete inventories or partial observations.

Collectors should not:

- Write directly to the database.
- Modify resolved entities.
- Perform identity reconciliation.
- Determine gap-analysis findings.
- Depend on internal ORM models.
- Access unrelated integration credentials through the supported SDK.

The SDK should use versioned, serializable data structures.

This allows an external collector protocol using JSON Lines, HTTP or another transport to be introduced later without redesigning the core data model.

Important security qualification: running collectors out of process does not automatically isolate credentials or establish a security boundary. Meaningful isolation requires restricted privileges, filesystem access, environment variables, network access and credential delivery.

Do not introduce automatic installation of arbitrary plug-ins from an online registry in the initial release.

### S8 — Packaging and quality

**Verdict: Agree with changes.**

Use a Debian-based Python slim image initially, with a multi-stage build for the frontend and backend dependencies. Alpine and distroless images may reduce image size or attack surface, but introduce potential compatibility, troubleshooting and native dependency complications that are not justified before measurement. The simulated lab is an excellent idea, but fixtures alone cannot validate network discovery behaviour. Add real virtual-network integration tests using Linux network namespaces, virtual Ethernet interfaces and bridges.

Recommended quality gates:

- Ruff.
- Mypy or Pyright.
- Pytest.
- Playwright.
- TypeScript type checking.
- Database migration testing.
- Dependency and licence scanning.
- Container vulnerability scanning.
- Multi-architecture build and runtime smoke tests.
- Resource consumption benchmarks.
- Collector contract tests.

The simulated lab should cover:

- Multiple VLANs.
- Multiple subnets.
- Virtual machines and containers.
- Devices with multiple interfaces.
- Duplicate hostnames.
- DHCP address changes.
- MAC address changes.
- Offline devices.
- Conflicting collector observations.
- Failed or incomplete scans.
- Missing credentials.
- Incorrect target topology.
- Remote probe disconnection.
- Devices appearing and disappearing.

Demo mode should operate on a synthetic environment without performing real network discovery.

## 4. Critical missing architectural requirements

### 4.1 Evidence and provenance model

This is the most important missing architectural decision.

Scavenger should distinguish between four layers:

1. **Observation:** What a collector reported.
2. **Resolved entity:** What Scavenger believes exists.
3. **Actual topology:** Relationships inferred from resolved entities and evidence.
4. **Target topology:** What the user expects to exist.

A collector reporting that an IP address responds to TCP port 443 does not establish that the device is a web server, that it belongs to a particular physical host, or that it is connected to a specific switch.

Each observation should carry, where applicable:

- Collector and collector version.
- Probe identifier.
- Scan execution identifier.
- Observation timestamp.
- Network scope.
- Subject identifier.
- Observation type and value.
- Evidence or supporting reference.
- Expiration or freshness policy.
- Confidence or evidence quality.

The system should preserve conflicting observations rather than simply allowing the latest collector to overwrite previous information.

### 4.2 Identity resolution

IP addresses, MAC addresses, hostnames and virtualization identifiers are not universally stable or globally unique.

Examples:

- DHCP can assign an old IP address to a new device.
- One physical device may have multiple MAC addresses.
- Virtual machines can move between hosts.
- A Proxmox VMID is meaningful within its cluster scope.
- Hostnames can be duplicated.
- MAC randomization can make one device appear to be several.
- Container identifiers may change after redeployment.
- Multiple networks may use overlapping private address ranges.

Use stable internal entity identifiers and maintain external identifiers as scoped, timestamped evidence.

Recommended matching strategy:

1. Exact matches using authoritative, scoped identifiers.
2. Deterministic matching rules.
3. Weighted matching using multiple weaker identifiers.
4. Ambiguity detection.
5. Manual merge, split and identity override.

Avoid irreversible automatic merges based on weak evidence.

The identity resolution engine must be independently testable and should not be embedded inside individual collectors.

### 4.3 Topology is a typed graph, not a tree

The proposed site → subnet → host → guest → service hierarchy is useful for presentation, but it is not an adequate underlying topology model.

A host may belong to multiple VLANs, a VM may have multiple network interfaces, a service may be exposed through a reverse proxy, and a physical switch may carry multiple networks.

Use a typed, directed multigraph represented relationally.

Potential relationship types include:

- `CONTAINS`
- `HOSTS`
- `CONNECTED_TO`
- `MEMBER_OF`
- `ROUTES_TO`
- `EXPOSES`
- `DEPENDS_ON`
- `OBSERVED_VIA`

Relationships should carry provenance and freshness independently of their endpoint entities.

The visual hierarchy should be derived from the graph rather than imposed on the underlying data model.

### 4.4 Discovery limitations and coverage

The product must explicitly communicate what it cannot discover.

ARP only operates within a reachable Layer 2 broadcast domain. ICMP may be blocked. Passive capture on a switched network does not reveal all unicast traffic. Traceroute cannot reliably reconstruct physical switch topology. An API integration may provide inventory without providing physical connectivity.

For example:

| Discovery method | Can establish | Cannot reliably establish |
|---|---|---|
| ARP | Local IP/MAC association | Remote VLAN inventory |
| TCP scan | Reachable listening port | Physical switch connection |
| LLDP | Advertised neighbour relationship | Complete endpoint inventory |
| Switch forwarding table | MAC observed on switch port | Definitive direct attachment |
| Proxmox API | VM and host relationships | Physical network path |
| DHCP | Address lease information | Current device availability |

Introduce a first-class discovery coverage model.

For every relevant scope, Scavenger should know:

- Which discovery methods are available.
- Which have executed successfully.
- Which are unavailable or unauthorized.
- How fresh the evidence is.
- Which topology properties remain unverifiable.

This is essential to delivering meaningful blind-spot analysis.

### 4.5 Gap analysis and target intent

The target topology should not simply be a frozen copy of the actual topology.

Users must be able to express expectations such as:

- This VM must exist.
- This VM may run on either of two hosts.
- This device must belong to the IoT VLAN.
- This service must be reachable on port 443.
- This device must not expose SSH.
- This subnet may contain unmanaged devices.
- This service must exist, but its IP address may change.
- This device is intentionally offline.

Consequently, the target model should support both explicit entities and declarative constraints.

Recommended reconciliation states:

- Compliant.
- Missing.
- Unexpected.
- Misplaced.
- Mismatched.
- Unknown.
- Stale.
- Ambiguous.
- Ignored.

A device should only be classified as missing when there is sufficiently recent and successful discovery coverage to support that conclusion.

Absence of evidence is not necessarily evidence of absence.

Also distinguish target compliance from changes since the previous scan. These are separate product capabilities.

### 4.6 Network privileges and deployment

Challenge the assumption that every deployment requires both `NET_RAW` and `NET_ADMIN`.

Ordinary TCP connections, API integrations and many multicast operations do not require these capabilities. Raw packet operations generally require `NET_RAW`, while `NET_ADMIN` should only be granted where a specific discovery mechanism demonstrably requires it.

Recommend supporting three deployment profiles:

**Unprivileged**

- API integrations.
- TCP discovery.
- DNS.
- Supported multicast operations.
- Remote probe ingestion.

**Local discovery**

- Host networking where required.
- Minimum necessary raw-packet capabilities.
- Local Layer 2 discovery.

**Remote probe**

- Discovery capabilities appropriate to the probe's network.
- Outbound connection to the central instance.
- No central UI or administrative API exposed.

The single-container requirement should mean one deployable container, not necessarily one operating-system process.

Avoid running the web application with unnecessary elevated privileges. A restricted discovery subprocess within the same container may provide a useful intermediate architecture, although it is not equivalent to full container isolation.

Proxmox unprivileged LXC deployments require explicit testing. Docker host networking inside an LXC shares the LXC's network namespace, not automatically the physical Proxmox host's network namespace or all VLANs.

### 4.7 Remote probe architecture

Remote probes should be designed into the observation model from the beginning, even if implementation is deferred.

A probe should:

- Establish outbound HTTPS connections.
- Authenticate using a unique, revocable identity.
- Receive only authorized discovery configuration.
- Report observations in batches.
- Support bounded local buffering during disconnection.
- Retry safely without duplicating observations.
- Report health, version and discovery capabilities.
- Identify the network scope of every observation.

The central instance should remain responsible for identity resolution, topology construction and gap analysis.

Avoid implementing distributed databases or peer-to-peer topology synchronization.

A probe should not require unrestricted access to the central instance's credentials.

### 4.8 Security and threat model

Read-only discovery is not equivalent to low-risk operation.

Scavenger will accumulate highly sensitive information about network infrastructure, exposed services, software versions and management credentials.

Additionally, scanned devices and third-party integrations must be treated as untrusted input sources.

The threat model should address:

- Malicious service banners.
- Malformed packets.
- Stored XSS through device names and metadata.
- SSRF through integration endpoints.
- Command injection in external collectors.
- Untrusted plug-in code.
- Credential leakage through logs and diagnostics.
- Compromised remote probes.
- Unauthorized scanning.
- Accidental exposure of the management interface.
- Resource exhaustion caused by hostile endpoints.

Credential encryption should use an authenticated encryption scheme through an established library, with a master key stored separately from the database.

Document the limitations of encryption at rest: it does not protect credentials from a compromised running application.

For integrations, prefer:

- Dedicated read-only API tokens.
- SNMPv3 where available.
- SSH host-key verification.
- Restricted SSH accounts and commands.
- TLS certificate verification.
- Explicit credential scopes.

Docker socket access deserves particular attention. A read-only filesystem mount of the Docker socket does not make the Docker API read-only. Use a properly restricted socket proxy and explicitly permitted API operations.

Scavenger should never require access to the unrestricted Docker socket.

### 4.9 IPv6 and network scope

IPv6 should be an explicit architectural requirement, even if full discovery support is deferred.

Do not assume that an IPv6 /64 can be swept using the same approach as an IPv4 /24.

IPv6 discovery should rely on:

- Neighbour Discovery Protocol.
- Router and switch information.
- DNS.
- Multicast observations.
- Known addresses.
- Integration inventories.

Network identity must also accommodate overlapping RFC1918 address spaces across different sites, VLANs and probe locations.

An IP address alone cannot be a globally unique entity identifier.

### 4.10 Product portability and operational ownership

An open-source infrastructure tool should make it easy for users to retain ownership of their data.

Provide:

- Documented backup and restore.
- Export of inventory and topology.
- Export and import of target designs.
- Configuration portability.
- Machine-readable reconciliation findings.
- Stable API access.
- Documented upgrade and rollback procedures.

Avoid making the frontend's React Flow serialization format the authoritative topology storage format.

## 5. Answers to specific reviewer questions

### Q1 — Python versus Go

I would select Python for the initial implementation.

| Criterion | Python | Go |
|---|---|---|
| Heterogeneous integrations | Excellent | Good |
| Raw networking | Good | Excellent |
| Runtime footprint | Moderate | Generally better |
| Deployment simplicity | Good with Docker | Excellent |
| Dynamic collector ecosystem | Excellent | More constrained |
| Contributor accessibility | Excellent | Good |
| AI-assisted development | Excellent | Excellent |
| CPU-intensive packet processing | More constrained | Generally better |
| Development speed for integrations | Excellent | Good |

The decisive consideration is that Scavenger's long-term value will depend on the breadth and quality of its integrations rather than maximum packet-processing throughput.

If profiling later identifies a specific performance bottleneck, that component can be moved into a Go or Rust subprocess without rewriting the application.

Do not introduce a second implementation language before a demonstrated requirement.

### Q2 — React Flow and ELK.js versus Cytoscape.js

Choose React Flow and ELK.js initially.

React Flow better aligns with the requirement for an editable target design, while Cytoscape.js is particularly strong for graph exploration and analysis.

The frontend benchmark should include:

- 100, 500 and 1,000 visible nodes.
- Representative edge counts.
- Custom device cards.
- Nested groups.
- Automatic layout.
- Dragging and zooming.
- Diff highlighting.
- Filtering.
- Collapsing and expanding subgraphs.

Benchmark on an ordinary laptop rather than only on development hardware.

If React Flow fails the benchmark, first investigate rendering simplification, grouping and progressive disclosure before adopting a second graph engine.

### Q3 — Graph comparison and identity matching

Do not use generic graph edit distance or graph isomorphism as the primary reconciliation mechanism.

Scavenger has domain-specific identities, relationship types, authoritative sources and target constraints. A deterministic, evidence-driven matching engine will be easier to explain, test and maintain.

Recommended pipeline:

```text
Collector observations
        |
        v
Validation and normalization
        |
        v
Identity resolution
        |
        v
Entity and relationship reconciliation
        |
        v
Materialized actual topology
        |
        v
Target constraint evaluation
        |
        v
Findings with supporting evidence
```

NetworkX may be useful for graph algorithms, path analysis and topology validation, but should not become the authoritative data model or identity engine.

A bipartite matching algorithm may be useful for certain ambiguous one-to-one matching problems. It is not a substitute for domain-specific identity rules.

Every finding should be explainable to the user.

### Q4 — Native sweeps versus external scanning tools

Build the basic discovery orchestration natively and delegate advanced scanning to optional external tools.

Do not bundle Nmap in the default image until its current licence terms have been reviewed specifically for this distribution model.

Nmap uses the Nmap Public Source License, which contains restrictions and conditions that should not be assumed compatible with AGPL distribution.

Likewise, review the exact versions and licences of Masscan, arp-scan, Scapy and any other networking libraries.

Distinguish between:

- Importing a library into the application.
- Invoking an independently installed executable.
- Redistributing an executable in the same container.
- Modifying and redistributing an external tool.

These arrangements can have different licensing implications. Subprocess execution is not an automatic exemption from redistribution obligations.

Maintain a dependency licence inventory and review direct and transitive dependencies in CI.

This review does not constitute a definitive legal determination of licence compatibility.

### Q5 — Existing projects worth studying

| Project | What Scavenger should learn from |
|---|---|
| Scanopy | Closest apparent product overlap; discovery, topology and distributed deployment |
| NetBox | Network inventory, IPAM and source-of-truth modelling |
| Diode | Structured ingestion and reconciliation with NetBox |
| NetAlertX | Lightweight discovery, device history and presence detection |
| Netdisco | SNMP discovery, switch forwarding tables and network topology |
| LibreNMS | Broad vendor integration and device discovery |
| Nmap | Service discovery and fingerprinting |
| OpenNMS | Discovery, topology and operational monitoring concepts |
| Nautobot | Network source-of-truth extensibility and data models |

Scanopy should receive particular attention before implementation because its apparent product overlap may be significant.

The review should establish:

- What it already does well.
- Whether it supports editable target topology.
- Whether it distinguishes observed and inferred topology.
- How it handles discovery provenance.
- Whether it provides target compliance and blind-spot analysis.
- Its current licence and contribution model.
- Whether extending it would be more efficient than creating Scavenger.

Do not integrate these projects simply because they exist.

Prefer optional integrations and import/export compatibility over making Scavenger dependent on running additional infrastructure.

The likely differentiator should be:

**Automatically discover the actual network, describe the intended network, and continuously explain the difference — including what cannot be verified.**

Current feature sets, project maturity and licences have not been independently verified in this review.

### Q6 — What will hurt in year two?

The largest foreseeable risks are:

| Risk | Mitigation |
|---|---|
| Unbounded historical data | Retention, compaction and change-based history |
| Incorrect entity merges | Reversible identity decisions and provenance |
| Collector API instability | Versioned SDK and contract tests |
| Vendor API changes | Isolated collectors and recorded response fixtures |
| SQLite write contention | Batched writes and measured workload |
| Multiple database implementations | Defer PostgreSQL support |
| Graph visualization complexity | Typed graph and progressive disclosure |
| Excessive integration maintenance | Collector ownership and compatibility matrix |
| Security vulnerabilities | Least privilege and untrusted-input handling |
| False-positive gap findings | Coverage-aware reconciliation |
| Probe version incompatibility | Versioned transport protocol |
| AI-generated architectural inconsistency | Explicit module boundaries and architecture tests |
| Feature creep into monitoring and management | Clear product non-goals |

The greatest long-term maintenance cost is likely to be vendor integration compatibility rather than the application framework.

## 6. Proposed overall stack

Retain Python with FastAPI, Pydantic, SQLAlchemy, Alembic and SQLite WAL; use a bounded asynchronous discovery engine with selectively isolated blocking operations, a lightweight persistent scheduling model, and a versioned streaming collector SDK. Use React, TypeScript, Vite, React Flow and ELK.js for the frontend, with generated API types and Server-Sent Events for progress updates. Package the application in a Debian slim multi-architecture Docker image, with no mandatory external services. Keep the observation, identity, topology and reconciliation engines independent of the web framework, database implementation and collector transport.

This is an evolutionary refinement of the proposed stack, not a replacement.

## 7. Recommended logical architecture

```text
             Web UI / REST API
                     |
          Application services
                     |
      +--------------+--------------+
      |              |              |
   Target         Actual          Findings
   design        topology
      |              |              |
      +-------- Reconciliation -----+
                     |
             Identity resolution
                     |
           Observation ingestion
                     |
       +-------------+-------------+
       |             |             |
    Active        Passive       Remote
   collectors     listeners      probes
       |             |             |
       +-------------+-------------+
                     |
              Network sources
```

Cross-cutting services:

- Persistence.
- Scheduling.
- Authentication and authorization.
- Credential management.
- Configuration.
- Discovery coverage.
- Audit and operational logging.

These are logical module boundaries, not separate microservices.

Use a modular monolith.

## 8. Recommended pre-implementation validation

Before committing to the complete stack, conduct a small number of disposable technical spikes.

### Spike A — Discovery and resource consumption

Validate:

- Python memory consumption.
- Concurrent TCP discovery.
- ARP discovery.
- Passive listening.
- /16 scan queue management.
- Operation under Docker and Proxmox LXC.
- Minimum required Linux capabilities.

### Spike B — Evidence and reconciliation

Create a synthetic network containing:

- Two subnets.
- A router.
- A switch.
- Two virtualization hosts.
- Multiple VMs and containers.
- A device with multiple interfaces.
- A device changing IP address.
- Conflicting observations.
- A failed collector.

Demonstrate that the engine can distinguish missing, stale, ambiguous and unverifiable entities.

### Spike C — Frontend performance

Build a representative React Flow graph with ELK layout, custom device nodes, nested groups and target editing.

Validate responsiveness and layout behaviour at the intended scale.

### Spike D — Persistence and history

Simulate several months of discovery observations.

Measure:

- Database growth.
- Write contention.
- Current topology query performance.
- Historical query performance.
- Backup and restore.
- Retention and compaction.
- Migration performance.

### Spike E — Competitive and licensing review

Review Scanopy and other relevant projects against Scavenger's intended differentiators.

Verify the exact licences of proposed dependencies and distribution mechanisms.

Determine whether a new implementation is justified before committing significant development effort.

## 9. Proposed acceptance criteria

The following are suggested engineering targets, not measured performance claims.

| Metric | Proposed target |
|---|---|
| Supported architectures | amd64 and arm64 |
| Deployment | One container, no mandatory external services |
| Idle memory | Below 200 MB where practical |
| Normal operating memory | Within 512 MB |
| CPU allocation | One core supported |
| Typical network | 50–500 devices |
| Large IPv4 scope | /16 without unbounded resource growth |
| Visible graph | 500 nodes with usable interaction |
| Initial database | SQLite |
| Scan recovery | Safe recovery after restart |
| Failed scans | No false missing-device conclusions |
| Default network writes | No remote configuration changes |
| Internet dependency | None for normal operation |
| Telemetry | Disabled by design |
| Backup and restore | Documented and tested |

Resource testing should include the complete container, database activity, collector dependencies and subprocesses, rather than only the Python process at idle.

## 10. Recommended implementation sequence

### Phase 0 — Architecture validation

- Competitive review.
- Licence verification.
- Threat model.
- Technical spikes.
- Observation schema.
- Identity and topology model.
- Collector contract.

### Phase 1 — Discovery foundation

- SQLite persistence.
- Scheduler and execution lifecycle.
- ARP, ICMP and TCP discovery.
- DNS and mDNS.
- Observation ingestion.
- Basic identity resolution.
- Inventory tables.
- Simulated lab.

### Phase 2 — Core product differentiation

- Actual topology visualization.
- Target topology editor.
- Adopt actual as target.
- Target versioning.
- Gap analysis.
- Discovery coverage and blind spots.
- Evidence inspection.

### Phase 3 — Authoritative integrations

- Proxmox.
- OPNsense.
- SNMP and LLDP.
- Docker.
- UniFi.
- Additional integrations based on community demand.

### Phase 4 — Extensibility and distributed discovery

- Remote probes.
- Public collector SDK.
- External collector protocol.
- Integration documentation.
- Collector compatibility testing.

Security, authentication, backup, migration and resource controls must be introduced alongside the relevant capabilities, not deferred until the final phase.

## 11. Additional architectural decisions required

Recommend creating additional architecture decision records before implementation:

| ID | Decision |
|---|---|
| S9 | Observation and provenance model |
| S10 | Entity identity and reconciliation |
| S11 | Typed topology graph |
| S12 | Target intent and constraint model |
| S13 | Discovery coverage and freshness |
| S14 | Network privileges and security boundaries |
| S15 | Remote probe protocol |
| S16 | Historical data retention |
| S17 | Authentication and credential management |
| S18 | Product scope and explicit non-goals |
| S19 | Competitive differentiation and build-versus-extend decision |

S9–S14 and S19 should be treated as foundational decisions rather than implementation details.

## 12. Explicit product non-goals

To protect the scope and maintainability of Scavenger, the initial product should not become:

- A network configuration management platform.
- A vulnerability scanner.
- A full infrastructure monitoring platform.
- A packet inspection or intrusion detection system.
- A replacement for enterprise IPAM.
- A general-purpose automation engine.
- A distributed orchestration platform.
- A comprehensive time-series metrics database.

Scavenger may integrate with tools in these categories without recreating them.

## 13. Final recommendation

Approve the proposed technology stack in principle, subject to the changes and validation described above.

Do not begin full production implementation until the evidence model, identity resolution, topology representation, target constraints and discovery coverage have been defined.

Keep the implementation a modular monolith with one default database, one frontend framework and one primary programming language.

Prioritize the ability to produce trustworthy, explainable topology and reconciliation findings over the number of discovery mechanisms supported.

Scavenger should compete on the quality of its understanding of the network, not simply the quantity of devices it discovers.

**Review limitations:** No live repository inspection, dependency licence verification, hardware benchmarks or library compatibility tests were performed. Performance targets and implementation sequencing are reviewer recommendations, not validated results or approved project decisions. These uncertainties should be resolved through Phase 0 before final architecture approval.
