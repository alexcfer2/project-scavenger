# Learning across homelabs — proposal (draft, 2026-12-06)

Idea (founder): Scavenger gets better at recognising devices by learning from what other homelabs have
identified, with users sharing only the bare minimum, and only if they choose to.

## Why it makes sense

- **Identification is the hardest part.** "Unknown device, Espressif MAC, port 80 open" could be a smart plug,
  a sensor or a camera. Users label these by hand; every other user with the same device repeats the work.
- **It fits the mission.** A safer homelab starts with knowing what every device *is*. An unidentified device
  is exactly the thing a user should be able to resolve quickly.
- **It's proven.** Fing (commercial) built its device recognition on crowd-sourced data; Fingerbank
  (PacketFence) shares DHCP fingerprints; nmap's service and OS databases grew from user submissions.
  Open-source homelab tools mostly ship hand-maintained lists (Scanopy: 420+ service definitions).

## What would be shared: a device *signature*, never the network

| Shared (only these, opt-in) | Never shared |
|---|---|
| MAC vendor prefix (first 3 bytes, OUI) | Full MAC, IPs, hostnames, SSIDs |
| Set of open ports (e.g. 80, 443, 1883) | Topology, which devices sit together |
| mDNS service types, SSDP/UPnP model string | Device names, user labels, notes |
| DHCP fingerprint (option list, vendor class) | Banners with free text, certificates, URLs |
| HTTP server header / page-title hash | Credentials, integration data |
| The user's confirmed **category** (e.g. "smart plug") + optional make/model | Anything about the user or location |

The user sees the exact payload before anything is sent, can exclude any device, and it is **off by default**.

## Risks and how to handle them

| Risk | Mitigation |
|---|---|
| Re-identification from a rare combination | Publish a signature only once **k independent labs** (e.g. 5) report it; drop free-text fields |
| Poisoning (false labels) | Consensus across many labs; weight by agreement; human review for new signatures |
| Contradicts "no telemetry / self-hosted" | Opt-in, off by default, payload preview, works fully without it; dataset public |
| Running a central service (cost, trust, GDPR) | Start **without** a server (phase 2 below); a service only if adoption justifies it |
| Licences of seed data | Check OUI (IEEE), Fingerbank and others before importing anything |

## Phased path

1. **Local learning (MVP-compatible).** Signatures + a bundled public signature file. When you label a device,
   your instance learns the signature and labels similar devices automatically. No sharing.
2. **Community signatures in git.** The signature file lives in a public repo. A "Share this signature"
   button prepares an anonymised pull request for the user to review and submit. No server, fully transparent.
3. **Opt-in submissions service (later, if adoption warrants it).** Anonymous batched submissions,
   k-anonymity threshold, consensus scoring, public dataset releases.

## Recommendation

Yes, as **a pillar, but not an MVP feature.** Design the signature format into the data model now (M1),
build local learning with the identification engine, and do phase 2 once there are users to learn from.
Phase 3 only with a clear reason, as it changes Scavenger from "nothing leaves your network" to "something
can leave, if you say so", which needs its own privacy statement.
