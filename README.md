<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/scavenger-logo-dark.svg">
  <img src="docs/brand/scavenger-logo.svg" alt="Scavenger" height="64">
</picture>

**See your whole home network, understand it, and keep it the way you want it.**

Scavenger finds everything on your network, draws how it's connected, and tells you in plain language what deserves your
attention. It's free, open source, runs on your own machine, and only ever looks: it can't change anything.

**[Try the live demo](https://scavenger.brazuca.work/demo/)** · [Website](https://scavenger.brazuca.work) · [Install](#install)

<a href="https://scavenger.brazuca.work/demo/">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/map-dark.png">
  <img src="docs/images/map-light.png" alt="A map of a home network: the internet, a router, and three networks of devices, beside a list of things worth attention">
</picture>
</a>

<sub>A made-up home. Every picture here is of invented devices.</sub>

> [!NOTE]
> **Early days.** It works well on the network it was built on. We're looking for people to try it on theirs:
> [tell us how it went](https://github.com/alexcfer2/project-scavenger/issues/new/choose).

## What it does

**Discovers.** Servers, phones, cameras and smart plugs, which network each is on, and which VM runs on which machine. Connect
your router or Proxmox and it sees the networks it can't reach by itself.

**Explains.** "Your password manager is open to the internet." "This camera keeps dropping out." "Your NAS is 92% full." What
it means and what to do about it, without the jargon.

**Remembers how it should be.** Draw your network the way you want it: add the switch nothing can see, plan a VLAN, drag
devices into it. Scavenger tells you when reality drifts.

<img src="docs/images/design.png" alt="The drawing board: networks as boxes, a switch being connected port by port">

**Keeps watch.** Response times and dropouts over time, how fast each device really is, and your internet speed.

<img src="docs/images/device.png" alt="A camera's panel, with a graph of its response time and missed pings">

## Install

On a Linux machine with Docker: a Proxmox LXC or VM, a mini PC, or a Raspberry Pi 4 or newer. Not Docker Desktop for Mac or
Windows, which can't see your real network.

```sh
mkdir scavenger && cd scavenger
curl -fsSLO https://raw.githubusercontent.com/alexcfer2/project-scavenger/main/compose.yaml
docker compose up -d
docker logs scavenger 2>&1 | grep "Setup code"
```

Open `http://<that machine>:8088`, enter the code, and it starts looking around.

**Update:** in the same folder, `docker compose pull && docker compose up -d`. Your data is kept.<br>
**Remove:** `docker compose down`, or `docker compose down -v` to erase its data too.

In a Proxmox LXC, switch on *nesting* under Options > Features.

## What it connects to

All optional. Each one adds to the map, and Scavenger shows you how to make a key that can only read.

| | Adds |
|---|---|
| **OPNsense** | Every network and device, not just the one Scavenger is on |
| **Proxmox** | VMs and containers, inside the machine they run on |
| **Docker** | The apps on each machine |
| **Synology** | Storage, disk health, network ports |
| **Cloudflare Tunnel** | What the whole internet can reach, and whether it asks for a login |
| **Tailscale** | Devices that reach you from elsewhere |
| **WireGuard** (Linux; wg-easy in beta) | Who has a key to your network |
| **[Home Assistant](docs/guides/HOME-ASSISTANT.md)** | Sends differences and alerts to your dashboards and phone |

Planned: UniFi, pfSense, TrueNAS, Unraid and other hypervisors.
[Tell us what you need](https://github.com/alexcfer2/project-scavenger/issues/new/choose).

## Is it safe?

- **It only looks.** No password guessing, no attacks, no changes.
- **Nothing leaves your home** unless you switch on something that needs to, like Cloudflare, and it says so first. The
  app has no accounts and never tracks you.
- **It's gentle.** Built not to set off intrusion detectors such as CrowdSec: [what it sends](docs/NETWORK-SAFETY.md).
- **Keys are encrypted,** and it asks for the weakest that will do: [what each one gives](docs/ACCESS.md).
- **Keep it at home.** Don't put Scavenger itself on the internet. Reach it from outside with a VPN.

How it's protected, and what it can't protect against: [docs/THREAT-MODEL.md](docs/THREAT-MODEL.md).
Found a hole? [SECURITY.md](SECURITY.md).

## Good to know

- It can't see cables. Lines to switches are ones you draw.
- It can't see Wi-Fi either, so it assumes: no cable drawn means Wi-Fi, and it's labelled that way.
- Coded with help from Claude. Over 190 tests run before every release.

## Development

Everything runs in Docker (no local Python needed):

```sh
export COMPOSE_FILE=compose.yaml:compose.dev.yaml
docker compose up -d --build                                # run it from this folder
docker compose --profile dev run --rm --build test          # test suite (simulated lab, no network)
docker compose --profile dev run --rm test ruff check .     # lint
```

Releasing: bump the version (see [CLAUDE.md](CLAUDE.md)), then push a tag like `v1.2.3`. GitHub tests, builds and publishes it.

Code: [`app/`](app/) (engine in `app/scavenger/model`, simulated lab in `app/scavenger/sim`).

## Licence

[AGPL-3.0](LICENSE); the [`schema/`](schema/) folder is Apache-2.0. Contributions under a [CLA](CLA.md): see
[CONTRIBUTING.md](CONTRIBUTING.md). Why it is the way it is: [docs/CONCEPT.md](docs/CONCEPT.md).

From the brazuca.work development team.
