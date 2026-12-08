# Scavenger — agent rules

- Open-source homelab discovery + actual/target topology + gap analysis. Design: `docs/CONCEPT.md`;
  access matrix: `docs/ACCESS.md`; prior art: `docs/LANDSCAPE.md`.
- Develop and test against the simulated lab (fixtures). Active probing of the home network's subnets by the
  running instance is approved (D2, 2026-12-06): hourly, read-only, rate-limited. One-off real scans from the
  development machine: keep them small and say so in the summary.
- Collectors are read-only. No vulnerability scanning, OS fingerprinting or credential guessing.
- No tokens or credentials in the repo; this is a public open-source project, so nothing homelab-specific
  (IPs, hostnames, MACs) in fixtures or tests either. Fixtures use made-up data.
- No install-specific defaults in code or UI either: no prefilled names, token IDs or example addresses taken
  from the founder's network (use neutral examples like router.lan, monitor@pve!readonly, 10.0.0.x).
- Releasing: bump `__version__`, `app/pyproject.toml`, `custom_components/scavenger/manifest.json` and add a `CHANGELOG.md` entry together (a test checks they
  agree). Installed copies compare themselves with CHANGELOG.md on GitHub main.
  Then push a `v<version>` tag to GitHub: `.github/workflows/release.yml` publishes ghcr.io/alexcfer2/scavenger.
- Record founder decisions in `docs/CONCEPT.md` section 8 with the date.
