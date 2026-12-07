<img src="docs/brand/scavenger-logo.svg" alt="Scavenger" height="64">

# Scavenger

**A network topology management tool for homelab hobbyists**, so they can confidently understand, manage and
document their own network, for safer homelabs.

Scavenger finds what's on your network, draws the actual topology, lets you design the target topology, and
shows the gaps, including what it can't verify. Open source, self-hosted, read-only.

Three pillars: **Discover** what's there · **Design** the network you want and see the gaps · **Community**:
learn how other homelabs do it ([docs/COMMUNITY.md](docs/COMMUNITY.md), opt-in).

- **Status:** concept v0.2 (2026-12-06). Design: [docs/CONCEPT.md](docs/CONCEPT.md). What needs credentials
  and why: [docs/ACCESS.md](docs/ACCESS.md). Prior art: [docs/LANDSCAPE.md](docs/LANDSCAPE.md).
- **Repo:** https://github.com/alexcfer2/project-scavenger (public).
- **Runs as:** one Docker container, from [`compose.yaml`](compose.yaml) (e.g. in a Proxmox LXC).
- **Licence:** [AGPL-3.0](LICENSE); the [`schema/`](schema/) folder is Apache-2.0. Contributions under a [CLA](CLA.md): see [CONTRIBUTING.md](CONTRIBUTING.md).
- **Copyright:** © 2026 brazuca.work.

## Install

On a Linux machine with Docker (a Proxmox LXC or VM, a mini PC, a Raspberry Pi 4 or newer). Not Docker Desktop for Mac or
Windows: it can't see your real network.

```sh
mkdir scavenger && cd scavenger
curl -fsSLO https://raw.githubusercontent.com/alexcfer2/project-scavenger/main/compose.yaml
docker compose up -d
docker logs scavenger 2>&1 | grep "Setup code"        # asked for once, to create your account
```

Then open `http://<this machine>:8088`. It scans the network it's on, then every hour.

**Update:** in the same folder, `docker compose pull && docker compose up -d`. Your data is kept.

**Remove:** `docker compose down`, or `docker compose down -v` to erase its data too.

Running an IDS such as CrowdSec on your router? Nothing to configure: see [docs/NETWORK-SAFETY.md](docs/NETWORK-SAFETY.md)
for what Scavenger sends and how it stays out of trouble.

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
