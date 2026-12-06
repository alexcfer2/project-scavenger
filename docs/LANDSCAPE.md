# Prior art (researched 2026-12-06)

Question: does something open source already do what Scavenger plans: discover a homelab, draw the actual
topology, let you design a **target** topology, and show the gaps?

Short answer: discovery and auto-topology for homelabs already exist (Scanopy/NetVisor). Target-vs-actual
("intent vs reality") exists in the enterprise world (NetBox + NetBox Assurance), but the drift engine there is
commercial and NetBox is heavy for a homelab. **A homelab-sized, open-source "design the target, see the gaps"
tool appears to be the open space.** Unverified: based on project READMEs and vendor pages, not hands-on tests.

| Project | What it does | Overlap with Scavenger | Gap |
|---|---|---|---|
| [Scanopy](https://github.com/scanopy/scanopy) (formerly NetVisor) | Self-hosted discovery + auto-generated topology for homelabs; daemon, scheduled scans. AGPL-3.0, commercial licence option | High: auto topology | No target design / gap analysis (as far as found) |
| [HomeLabInfo](https://awesome.ecosyste.ms/projects/github.com%2Fgregluffy%2Fhomelabinfo) | Homelab discovery + visualisation | Medium | Early-stage |
| [NetMap](https://github.com/xoriin/netmap) | Small-network map, IP tracking, outage watch | Medium | Monitoring focus, no target |
| NetAlertX (ex Pi.Alert), WatchYourLAN | New-device alerts from ARP scans | Discovery + change alerts | No topology/target |
| Netdisco, LibreNMS | SNMP/LLDP discovery, L2 topology, monitoring | Physical topology via switches | Enterprise-style, needs managed switches |
| NetBox (+ topology-views plugin) | Source of truth = **intended** state; manual or imported | Target model | Not discovery; heavy |
| NetBox Discovery + Diode | Open-source discovery agent feeding NetBox | Discovery → intended-state store | Drift detection is **NetBox Assurance (commercial)** |
| phpIPAM | IP address management, subnet scans | Inventory of IPs | No topology/target |

## Implications for Scavenger

1. **Differentiator:** target topology + gap analysis (missing, unexpected, misplaced, misconfigured), sized and
   priced (free) for a homelab.
2. **Don't rebuild what's good:** consider importing from / exporting to NetBox and Scanopy rather than competing
   on raw discovery. A Diode-compatible export could make Scavenger useful to NetBox users too.
3. **Licence:** pick early (D8). AGPL-3.0 (like Scanopy) protects against closed SaaS forks; MIT/Apache-2.0 is
   easier for adoption.
4. **Done 2026-12-06:** Scanopy run in the dev lab. Rich (L2 via LLDP/SNMP, VLANs, Proxmox/Docker/UniFi,
   digests) but aimed at IT teams: Postgres + server + privileged daemon, many concepts and options. Founder's
   verdict: way too complex for homelab hobbyists. **Decision: build Scavenger**, competing on simplicity
   (first-run insights, guided next steps), target-vs-actual gaps, and community knowledge.

Sources: [netvisor-io/netvisor](https://github.com/netvisor-io/netvisor),
[Scanopy README](https://cdn.jsdelivr.net/gh/scanopy/scanopy@main/README.md),
[Scanopy review](https://www.positioniseverything.net/tools/scanopy/),
[NetBox topology + LibreNMS guide](https://www.pistack.xyz/posts/2026-05-02-self-hosted-network-topology-mapping-netbox-librenms-auto-discovery/),
[Netdisco vs LibreNMS](https://www.pistack.xyz/posts/2026-04-25-netdisco-vs-librenms-vs-opennetadmin-network-discovery-guide-2026/),
[NetBox Discovery announcement](https://netboxlabs.com/blog/announcing-netbox-discovery-infrastructure-design-operational-reality/),
[NetBox Assurance docs](https://netboxlabs.com/docs/assurance/),
[WWT: intended vs actual state](https://www.wwt.com/blog/your-network-inventory-is-lying-to-you).
