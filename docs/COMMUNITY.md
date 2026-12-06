# Scavenger Community — concept (draft v0.2, 2026-12-06)

**Founder's concept:** Scavenger helps design the whole homelab topology *with the community*:

- **Tips from other homelabs:** "80% of homelabs give this kind of device a static IP", "Cameras usually sit
  on their own VLAN". You see how your topology compares to others.
- **Shared feedback:** people comment on devices, VLAN layouts and so on, and others can see it.
- Needs a **central server**, run by the founder.

So Scavenger has three pillars: **Discover** (what's there), **Design** (target and gaps), **Community** (how
others do it, and what they've learned).

## 1. How it fits together

```
 Your homelab (self-hosted, works fully offline)            Scavenger Community (central, run by founder)
 ┌───────────────────────────────┐   opt-in, anonymised   ┌──────────────────────────────────────┐
 │ Scavenger instance            │ ── lab profile ──────▶ │ Aggregated statistics (k-anonymous)  │
 │  discover · design · gaps     │                        │ Device catalogue (signatures, models)│
 │  shows tips + community notes │ ◀── stats, tips, ───── │ Community notes and feedback         │
 └───────────────────────────────┘     notes, signatures  │ Curated recommendations              │
                                                          └──────────────────────────────────────┘
```

Rule: **the local product never depends on the hub.** Without it, Scavenger still discovers, designs and
finds gaps. The hub adds comparison and community knowledge.

## 2. The four things the hub provides

| # | Feature | Example | Data needed from labs |
|---|---|---|---|
| H1 | **Device identification** | "This is probably a Shelly Plug S" | Device signatures (OUI prefix, ports, mDNS/DHCP fingerprint) + confirmed type |
| H2 | **Topology benchmarks** | "80% of labs give NAS devices a static IP"; "62% put cameras on a separate VLAN" | Per lab, per device *category*: IP method, VLAN role (main/IoT/guest/mgmt), exposed ports. Counts only |
| H3 | **Recommendations** | "Cameras usually sit behind a VLAN with no internet access, because…" | None: curated, with reasons and sources |
| H4 | **Community notes** | Notes on a device model or a VLAN pattern: "Firmware 2.x opens telnet, disable it" | Posts by signed-in users |

**Important distinction: common ≠ recommended.** "80% do X" can be a bad habit (most cameras on the main LAN
is common, not safe). The UI keeps **What others do** (H2, statistics) separate from **What's recommended**
(H3, curated, with reasons). For "safer homelabs", H3 leads and H2 adds context.

**Cold start:** statistics are meaningless with few labs. Launch with H3 (curated recommendations) and H1 (a
seeded device catalogue); H2 appears per statistic only once enough labs contribute (e.g. ≥ 50).

## 3. Privacy: what a lab profile is

A lab profile is a list of anonymous facts *per device category*, never per device:

```json
{ "schema": 1, "instance": "random-rotating-id",
  "devices": [ {"category": "ip-camera", "count": 3, "ip": "static", "vlan_role": "iot", "internet": "blocked"},
               {"category": "nas", "count": 1, "ip": "static", "vlan_role": "main", "ports": ["smb", "https"]} ],
  "network": {"vlans": 4, "has_iot_vlan": true, "has_guest_vlan": true} }
```

Never sent: IPs, MACs, hostnames, names, labels, notes, credentials, topology edges, location.

- **Opt-in, off by default**, with a preview of the exact payload; per-device exclusion; delete-my-data.
- **k-anonymity:** a statistic or signature is shown only when ≥ k independent labs contribute.
- **Rotating instance ID**, no account needed to contribute statistics; an account only to post notes.
- Even counts can reveal a lot about a rare setup, so rare combinations are dropped, not shown.

## 4. Community notes (H4): the hard part is people, not code

User-generated content brings: spam, abuse, wrong or dangerous advice, moderation workload, takedown and legal
requests. Needed from day one: accounts, reporting, moderation tools, a code of conduct, voting or "helpful"
marks, and a clear line between community notes and Scavenger's own recommendations.

Simpler first step: notes live on **device pages** and **pattern pages** only (not free-form forums), and
link out to existing communities (r/homelab, forums) instead of replacing them.

## 5. Running the central server: what it means for the founder

| Topic | Implication |
|---|---|
| Hosting | Cloud, not the homelab (a public service at home is a risk). Cloudflare (already used for brazuca.work) fits: Workers + D1/R2, low cost at small scale |
| Cost | Small at first; grows with users. Statistics are cheap; notes and images less so |
| Legal | Privacy policy, terms of use, data deletion process; GDPR applies to EU users, the Privacy Act to Australians. The AI-BOS doc notes the legal entity isn't set up yet |
| Moderation | Someone has to do it (or tooling + volunteers). Echo (feedback triage) could help here |
| Trust | Hub code open source too (AGPL), dataset published, so users can check what happens to their data |
| Sustainability | Possible later model, like Home Assistant + Nabu Casa: free self-hosted product, optional paid extras. Not decided |

## 6. Phasing

1. **MVP (local only):** data model carries device categories and signatures; local learning from your own labels.
2. **Hub v1 (read-only to users):** curated recommendations (H3) and a seeded device catalogue (H1); instances
   download them. No data leaves any lab. Can be a static file on a CDN, no server code.
3. **Hub v2 (opt-in contributions):** lab profiles and signatures → statistics (H2) with k-anonymity.
4. **Hub v3 (community notes):** accounts, notes on device and pattern pages, moderation.

## 7. Decisions

| # | Decision | Answer (2026-12-06) |
|---|---|---|
| C1 | Three pillars; common ≠ recommended | Agreed |
| C2 | Hub hosting | **Cloudflare** (2026-12-06): Workers (API, TypeScript) + D1 (database) + R2 (files) + Queues/Cron |
| C3 | Name | Keep **Scavenger** for now (2026-12-06). No network/homelab product of that name found; some unrelated software trademarks exist, check before launch |
| C4 | Identity | Own user accounts; each homelab gets an ID on the server. Security design delegated to Claude (to write: HUB-SECURITY.md) |
| C5 | Moderation | Founder moderates at launch. Design a path for trusted contributors to become moderators by community decision (§8) |
| C6 | Legal first | Yes: privacy policy and legal entity before hub v2 receives any data |

## 8. Moderation design (direction, 2026-12-06)

Founder moderates at first; the system should let the community grow its own moderators. Proven models:
**Discourse trust levels** (automatic levels earned by reading, posting and being marked helpful; higher levels
can flag, edit, recategorise) and **Stack Exchange** (reputation unlocks privileges; moderators elected).

Proposed:
1. **Trust levels 0–3**, earned automatically: new → member (can post) → regular (flags count more, can edit
   tags) → trusted (can hide spam immediately, pending review).
2. **Moderators** chosen from trusted users by **community vote**, confirmed by the founder; term-based,
   removable by the same process.
3. **Assisted queue:** automatic filters and AI triage sort reports; humans decide. Every moderation action is
   logged and visible to other moderators.
4. **Appeals** go to a different moderator or the founder.
