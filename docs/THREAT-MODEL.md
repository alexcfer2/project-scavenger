# Scavenger — threat model (P0.4, v0.1, 2026-12-06)

Scavenger only looks, but what it holds is sensitive: a map of a home network, the services on it, and
read-only credentials for routers, hypervisors and other systems. It also reads data from every device it
scans, so **every scanned device is an untrusted input**. This document lists what we protect, from whom,
and the design rules that follow. It applies to the self-hosted app; remote probes and community features are
covered where they touch the app.

## 1. What we protect

| Asset | Why it matters |
|---|---|
| Integration credentials (Proxmox token, router login, SNMP, SSH keys) | Read-only, but they open doors to core systems |
| The network map and inventory | A ready-made reconnaissance report for an attacker |
| The user's account and sessions | Control of the above |
| The user's network itself | Scavenger must never become a tool that harms it or others (floods, scans of strangers) |
| User trust (privacy) | Nothing leaves the homelab unless the user explicitly sends it |

## 2. Who might attack, and how

| Adversary | Example |
|---|---|
| A device on the LAN (compromised IoT, a guest's laptop) | Sends a hostname or banner with script in it; races to create the admin account; floods the scanner |
| Someone who reaches the web UI | Guesses passwords; abuses an integration URL to reach other systems (SSRF) |
| A malicious or buggy plug-in | Reads credentials it shouldn't; sends data out |
| A compromised dependency or image | Supply-chain code inside the container |
| The community server, or someone impersonating it | Sends tips or signatures with hostile content |
| The user, by mistake | Points scans at the internet; exposes the UI publicly |

## 3. Architecture rules (trust boundaries)

```
  browser ──HTTPS/HTTP──▶ web app (uid 10001, no capabilities)
                              │ local socket: fixed, validated job types only
                              ▼
                        discovery helper (uid 10001, cap_net_raw only, via capability-marked interpreter)
                              │ raw ARP/ICMP, TCP, mDNS
                              ▼
                           the LAN  ◀── every reply is untrusted input
```

1. **Privilege split (from P0.3).** The web app and integrations run as a non-root user with **no**
   capabilities. Only the discovery helper holds `NET_RAW`, and it accepts a small set of typed jobs
   (sweep CIDR X with method Y at rate Z) from the app, validated against the configured scope. A bug in the
   web app cannot turn the helper into a general packet tool.
2. **Container:** `cap_drop: ALL`, `cap_add: NET_RAW`, non-root user (10001), memory limit, read-only root
   filesystem with writable `/data` only. The ARP helper is a small C program carrying the file capability
   `cap_net_raw+ep`; it validates its own arguments (private ranges only, /16–/30, networks the interface is on,
   1–1000 pps).
   *Found in M2:* `no-new-privileges` cannot be used: it stops any program started inside the container from
   gaining file capabilities, so the helper would never work (it only worked when Docker launched it directly,
   which is how the P0.3 spike passed). Instead, the image has **no setuid/setgid programs** (removed and
   checked at build), and the container's capability bounding set is `NET_RAW` only, so nothing in the
   container can ever hold more than that.
3. **No Docker socket.** The Docker integration only via a restricted socket proxy allowing read-only GETs.

## 4. Threats and mitigations

### 4.1 Hostile data from scanned devices
- Names, banners, mDNS/SSDP strings, HTTP titles and certificates are **data, never markup or code**.
  Svelte escapes by default; `{@html}` is banned for anything derived from scans (lint rule).
- Strict **Content Security Policy** (no inline scripts, same-origin only).
- Every field is length-limited and stripped of control characters at ingestion (schema `maxLength`).
- Parsers are bounded: maximum response sizes, timeouts, no recursion on untrusted structures.
- Device data never reaches a shell, a SQL string or a file path (parameterised queries only).

### 4.2 Taking over the instance
- **First-run claim:** the admin account can only be created with a **one-time setup code** printed in the
  container log (`docker logs scavenger`). A device on the LAN can't race the owner to create it.
- Passwords hashed with **Argon2id**; login rate limits and lockout backoff.
- Sessions: `HttpOnly`, `SameSite=Strict`, `Secure` when served over HTTPS; CSRF token on state changes;
  idle and absolute timeouts. Optional TOTP / passkeys after MVP.
- All API endpoints require a session or a scoped API token; no anonymous read access.

### 4.3 Credentials
- Stored encrypted with **authenticated encryption** (AES-256-GCM via `cryptography`), per-record nonce.
- **Master key outside the database:** generated on first use into `/data/keys/master.key` (mode 600), or supplied
  as a Docker secret via `SCAVENGER_MASTER_KEY_FILE`. A copy of the database alone reveals nothing. Each secret is
  bound to its purpose (AES-GCM associated data), so one can't be swapped in for another.
- **Self-signed router certificates are pinned before any credential is sent:** the certificate is fetched without
  credentials, shown as a fingerprint, stored, and from then on it is the only one trusted (tested with a real
  TLS handshake: the pinned certificate connects, any other is refused).
- Honest limit, stated in the docs: encryption at rest does not protect credentials from a compromised
  running app; least-privilege tokens do. Every integration's setup page says exactly which read-only role to
  create ([ACCESS.md](ACCESS.md)).
- Never logged: a redaction layer masks known secret fields; diagnostic bundles are redacted.
- Credentials are scoped: each integration can only read its own.

### 4.4 Scavenger used against others (or by mistake)
- **Default scope: only the networks the host is directly on.** Other ranges must be added explicitly.
- **Public (internet) address ranges are refused by default**; only private ranges (RFC 1918, CGNAT, ULA,
  link-local) are scannable unless an advanced setting is switched on with a clear warning.
- Rate limits per scope (default gentle), exclusion lists, no overlapping scans, bounded queues.
- **Don't trip the user's own IDS** (found in testing: a CrowdSec ban): port checks at most daily per device,
  one port at a time with pauses, none across the router by default, no scan on restart. See NETWORK-SAFETY.md.
- No vulnerability probing, credential guessing or exploit checks: insights use only what discovery already
  observes (MODEL.md §10.3).

### 4.5 Server-side request forgery through integrations
- Integration URLs are the user's choice and may be private by design, so we limit what a request can do:
  `http`/`https` only, no redirects to other hosts, block link-local metadata addresses (169.254.0.0/16),
  timeouts, response size limits, TLS verification on by default (per-integration opt-out for self-signed
  certificates, with certificate pinning offered).

### 4.6 Plug-ins
- Installed plug-ins are **trusted code** and documented as such; no automatic install from the internet.
- Plug-ins receive only their own configuration and credential through the SDK, emit observations only, and
  have no database access. (This is a convention, not a sandbox; stated plainly.)

### 4.7 Resource exhaustion
- Bounded queues and concurrency (P0.3), per-scan time limits, caps on entities per scan and on stored
  string sizes; passive listeners debounce before writing.

### 4.8 Community features (opt-in)
- The app can only send documents matching `schema/v1/lab-profile` and `device-signature`; the user sees
  the exact payload first. Requests are signed with the homelab key.
- Everything received (tips, signatures, notes) is untrusted: validated against the schema, rendered as text.
- Works fully with the community switched off; no telemetry ever.

### 4.9 Exposure and supply chain
- The UI is meant for the LAN. Docs warn against exposing it to the internet; recommend a VPN or Tailscale
  for remote access. HTTPS supported (own certificate or reverse proxy).
- Dependencies pinned with a lockfile (`uv`), CI dependency and container scanning, minimal base image,
  reproducible builds; signed images later.

### 4.10 Remote probes (later)
- Unique, revocable token per probe; outbound HTTPS to the main instance only; the main instance validates
  every observation's scope against what that probe is allowed to report.

### 4.11 Review of 2026-12-07 (version 0.11.0)
Found by attacking a running copy, and fixed, each with a test:
- Many wrong passwords sent at once got past the limit of five a minute (17 of 60 were tried). Tries now count first.
- Anyone could send requests of any size before signing in. They're refused above 2 MB, before anything reads them.
- Sign-in was only ever unencrypted. HTTPS now runs beside it (port 8089), and can be made the only way in.
- A router or Proxmox address starting with http:// would have sent its key unencrypted. Refused.
- There was no way to change a password or sign other browsers out. There is now.
- Files in the data folder were readable by other users of the same machine. Now only by Scavenger.

Known limits: browsers share cookies between ports, so over plain HTTP another app on the same machine's address could
see Scavenger's sign-in cookie (over HTTPS it can't). Speed tests, wg-easy's status and Docker's app list cross the home
network unencrypted unless stated otherwise on their own pages.

## 5. Out of scope (stated in the docs)

- Protecting against an attacker who already controls the Docker host.
- Making untrusted plug-ins safe.
- Detecting attacks on the network (Scavenger is not an IDS).

## 6. Checks to build into CI

- Lint: no `{@html}` with scan-derived data; no string-built SQL; no `subprocess` with shell=True.
- Tests: hostile-name fixtures (script tags, control characters, 10 KB banners) render as text; public
  ranges refused by default; first-run claim requires the setup code; credentials never appear in logs.
