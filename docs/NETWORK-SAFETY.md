# Network safety: what Scavenger sends, and living with firewalls and IDSes

Scavenger looks at your network, and looking means sending some traffic. Homelabs often run an intrusion
detection or prevention system (CrowdSec, Suricata, Snort, Zenarmor) on the router. Those are built to notice
exactly what a discovery tool does, and to **ban** the address that does it. This page says what Scavenger sends,
how it stays below those thresholds, and what to configure so it never gets anything banned.

## What happened in testing (the reason for these defaults)

During development, Scavenger's port checks got a hypervisor banned by the router's CrowdSec for about three
hours (`firewallservices/pf-scan-multi_ports`), cutting off all access to it through the router:

1. Scavenger checked about 14 ports on the hypervisor, in a burst, and again every time it was restarted.
2. The hypervisor had the **wrong netmask** (/24 on a /22 network). It treated Scavenger as being on another
   subnet and sent its replies through the router, while Scavenger's requests went to it directly.
3. The router's firewall saw replies with no matching connection, blocked and logged them, and CrowdSec read
   "this host is port-scanning" and banned **the hypervisor**.

Nothing was wrong with any single packet; the pattern was the problem, and one misconfigured host made it
visible to the firewall. Scavenger must behave safely even when the network has mistakes like that.

## What Scavenger sends by default

| Check | When | What | Crosses the router? |
|---|---|---|---|
| ARP sweep | Every scan (hourly) | One ARP request per address of the networks this machine is directly on | Never (ARP can't) |
| mDNS listening | Every scan | Listens; asks once per service type | Never |
| Reverse DNS | Every scan | One lookup per device, to your DNS server | Only if your DNS server is on another subnet |
| Port check | **At most once a day per device** | One TCP connect per port, **one port at a time with an ~8 s randomised pause**, 14 common ports | **No**: only devices on directly attached networks |
| Web page | After a port check, on open web ports | One `GET /` (title and server name only) | No |
| Router API (OPNsense) | Every scan, if connected | Read-only API calls to the router | Router only |
| Tailscale API | Every scan, if connected | Reads the device list from api.tailscale.com; never contacts the devices | Yes, to the internet |
| Cloudflare API | Every scan, if connected | Reads tunnels and logins from api.cloudflare.com; never opens the public addresses | Yes, to the internet |
| Ping tracking | **Off until switched on.** Then about every 5 minutes | Three pings (ICMP echo) per known device, one device at a time, spread evenly: never a sweep. Devices that don't answer are left alone for hours | Yes, for devices on other networks |
| Internet speed test | Only when you press it, or nightly if you switch it on | Up to 400 MB to and from speed.cloudflare.com | Yes, to the internet |
| Update check | Only when you press Check now, or daily if you switch it on | Downloads the public changelog from GitHub | Yes, to the internet |
| Proxmox API | Every scan, if connected | Read-only API calls to Proxmox | Depends where Proxmox is |

- **Devices on other networks** (VLANs behind the router) are learned **only from the router's and Proxmox's
  APIs**, never by probing them. Probing them is an opt-in (`SCAVENGER_PROBE_ROUTED=1`), because that traffic
  passes through the router's firewall and IDS.
- **No scan on restart** if one finished within the scan interval. Upgrades and restarts don't cause bursts.
- **Only private ranges** (10/8, 172.16/12, 192.168/16) are ever swept; the ARP helper refuses anything else.
- No vulnerability checks, no OS fingerprinting, no credential guessing (THREAT-MODEL.md §4.4).

With these defaults one device sees at most a handful of connection attempts per minute, once a day, well below
typical "multi-port scan" thresholds. That is a design target, not a guarantee for every IDS configuration.

## What you need to configure: nothing

**Design rule (founder decision, 2026-12-06): Scavenger must not require an IDS allowlist.** A normal homelab
with CrowdSec, Suricata or Zenarmor running at default settings must be able to run Scavenger safely as
installed. The defaults above exist for that; any future check that could look like a scan must be opt-in.

Helpful but optional:

1. **Allow Scavenger to reach your hypervisor's API port** (Proxmox: 8006) through any host firewall, if you
   connect Proxmox.
2. **Check netmasks** on servers with static addresses. A host whose netmask is narrower than the real network
   sends some replies through the router, where they look like an attack. (Scavenger may warn about this in a
   future version when it can detect it.)
3. If you enable `SCAVENGER_PROBE_ROUTED`, an IDS allowlist entry for Scavenger's (fixed) address avoids false
   alarms. Not needed otherwise.

## If something suddenly can't be reached

If a device (or Scavenger itself) stops answering from other subnets, over VPN or remotely, but still works from
its own network, **suspect an IDS ban before a failure**:

- CrowdSec on OPNsense: *Services → CrowdSec → Decisions*, or `cscli decisions list` on the router. Remove the
  decision with `cscli decisions delete --ip <address>`, then fix the cause (allowlist, netmask).
- Scavenger never sees bans directly. A future version will flag "stopped answering from everywhere at once"
  as a possible ban, and can read CrowdSec decisions if you connect it read-only.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `SCAVENGER_INTERVAL_MINUTES` | 60 | Presence scan interval |
| `SCAVENGER_PORT_CHECK_HOURS` | 24 | How often each device's ports are checked again |
| `SCAVENGER_PORT_GAP_SECONDS` | 8 | Pause between two ports on the same device |
| `SCAVENGER_TCP_PORTS` | 14 common ports | Comma-separated list, to check fewer or other ports |
| `SCAVENGER_PROBE_ROUTED` | 0 | 1 = also port-check networks behind the router (firewall and IDS will see it) |
| `SCAVENGER_RATE_PPS` | 200 | ARP packets per second during the sweep |
