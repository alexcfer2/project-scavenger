# What Scavenger can see, with and without tokens

Rule: every collector is **read-only**. Credentials are optional; each one unlocks specific facts, listed below,
so a user can decide what to grant. Credentials never live in the repo or the database in plain text.

## Without any credentials

| Method | Gives | Limits |
|---|---|---|
| ARP / neighbour table of the Scavenger host | IP ↔ MAC on its own segment, vendor (OUI) | Only the local L2 segment |
| ARP sweep (local subnet) | Every live host on the segment, even ones that ignore ping | Local segment only; needs `NET_RAW` |
| ICMP / TCP ping sweep (any routed subnet) | Live hosts on other subnets | No MAC across routers; firewalls hide hosts |
| TCP connect on a port list | Open ports → likely services (SSH, HTTP, MQTT…) | Guesses service from port/banner |
| Banner / HTTP title / TLS certificate | Service name, version, hostnames in certs | Only what the service exposes |
| mDNS, SSDP/UPnP, NetBIOS, LLMNR listening | Device names, models, advertised services (printers, Chromecasts, HA) | Broadcast/multicast: local segment only |
| DHCP broadcast listening | Hostnames and vendor class of clients joining | Local segment; only at lease time |
| Reverse DNS | Names from your DNS server | Only if PTR records exist |
| Traceroute | Router hops between subnets (L3 topology) | No switches, no L2 paths |

**What you can't get without credentials:** which switch port or Wi-Fi AP a device is on (physical topology),
VLAN membership, which VM/container runs on which host, MACs on other subnets, firewall rules, services bound
to localhost or behind NAT.

## With read-only credentials

| Source | Credential (least privilege) | Unlocks | Why it matters |
|---|---|---|---|
| Proxmox VE API | API token, role `PVEAuditor` | Nodes, VMs/LXCs, bridges, VLAN tags, guest IPs (via guest agent), storage | Host → guest → service relationships |
| Router / firewall (OPNsense, pfSense, OpenWrt, MikroTik, UniFi gateway) | Read-only API user | DHCP leases + ARP for **all** subnets, VLANs, routes, firewall rules | Cross-subnet MACs and names; "should this be reachable?" |
| Managed switches | SNMP v2c read community or v3 read-only user | LLDP/CDP neighbours, MAC address tables, port VLANs | Physical/L2 topology: device → switch port |
| Wi-Fi controller (UniFi, Omada) | Read-only admin | Wireless clients, which AP, signal | Wireless part of the topology |
| Docker hosts | No password: a helper ([socket-proxy](https://github.com/wollomatic/socket-proxy)) on the Docker machine that answers only `/version` and `/containers/json`, only to Scavenger's address. Anything that answers more is refused | Running apps and their published ports. Commands, labels and mounts (which can hold secrets) are dropped | Services inside hosts |
| Home Assistant | Long-lived token of a non-admin user | Integrations, devices and their IPs | Names and roles of IoT devices |
| DNS (Pi-hole, AdGuard Home) | API key / read-only user | Client names, local DNS records | Better names |
| Synology NAS | SNMPv3 user (SHA + AES). Not the web login: that needs an administrator | Model, volumes, disk and pool health, network ports and speeds. Serial numbers aren't asked for | Is my data safe; link speeds |
| NAS (TrueNAS, Unraid) | Read-only API key | Shares, apps/containers | Services on the NAS |
| Tailscale | OAuth client with only Devices > Core > Read. **Contacts api.tailscale.com over the internet**; credentials that can do more than read are refused | Remote devices, which home devices are on Tailscale, which networks are shared | Remote access is part of the topology. The OPNsense plugin also has this list, but its one privilege also allows changing Tailscale, so it isn't used |
| WireGuard | wg-easy's own status page (optional password), or a helper next to plain WireGuard. Not OPNsense: the privilege that shows its status can also restart it | Who can connect and when they last did. Public keys and where people connect from aren't stored | Every device is a key to your network |
| Cloudflare ([guide](guides/CLOUDFLARE.md)) | API token: Account > Cloudflare Tunnel > Read and Access: Apps and Policies > Read (plus Zone > Zone and DNS > Read for tunnels set up in a file). **Contacts api.cloudflare.com over the internet.** Cloudflare doesn't reveal what a token may do, so a too-powerful one can't be refused | Public addresses, where they lead, whether a login is asked for | What the whole internet can reach is the most important part of a safe homelab |
| Any Linux host | SSH key for a restricted user, fixed read-only commands (`ip addr`, `ss -tlnp`, `docker ps`) | Interfaces, listening services incl. localhost | Hidden services; ground truth per host |

## Multiple subnets / VLANs

Layer-2 methods (ARP, mDNS, DHCP) only work on the segment Scavenger sits on. For other VLANs, either:
1. use the router API (one credential, covers all subnets), or
2. run a lightweight **probe** (same container, probe mode) on each VLAN that reports to the main instance.

## Container and LXC requirements

- Docker: `network_mode: host` and `cap_add: [NET_RAW, NET_ADMIN]` for ARP sweeps and multicast listening.
- Proxmox LXC: `nesting=1` for Docker. Unprivileged LXC works; the LXC's NIC must be on (or trunked to) the
  segments to be scanned at layer 2.
