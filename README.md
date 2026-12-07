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

## Try it

```sh
docker compose up -d                                   # scans the network it's on, then every hour
docker logs scavenger 2>&1 | grep "Setup code"        # asked for once, to create your account
```

Then open `http://<this machine>:8088`.

Running an IDS such as CrowdSec on your router? Read [docs/NETWORK-SAFETY.md](docs/NETWORK-SAFETY.md) first:
what Scavenger sends, its gentle defaults, and the allowlist to add.

## Development

Everything runs in Docker (no local Python needed):

```sh
docker compose --profile dev run --rm test             # test suite (simulated lab, no network)
docker compose --profile dev run --rm test ruff check . # lint
```

Code: [`app/`](app/) (engine in `app/scavenger/model`, simulated lab in `app/scavenger/sim`).
