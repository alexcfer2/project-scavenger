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

## Try it (early: no screens yet, results through the API)

```sh
docker compose up -d                                   # scans the network it's on, then hourly
docker compose logs scavenger | grep "Setup code"     # the code for the API, until accounts exist
curl -H "Authorization: Bearer <setup code>" http://localhost:8088/api/v1/graph
```

## Development

Everything runs in Docker (no local Python needed):

```sh
docker compose --profile dev run --rm test             # test suite (simulated lab, no network)
docker compose --profile dev run --rm test ruff check . # lint
```

Code: [`app/`](app/) (engine in `app/scavenger/model`, simulated lab in `app/scavenger/sim`).
