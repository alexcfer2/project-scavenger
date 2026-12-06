# Scavenger schema

The contract between a Scavenger instance and the Scavenger Community server: lab profile, device signature,
tips and notes, as versioned JSON Schema. Nothing outside these schemas is ever sent by the app.

Licensed under **Apache-2.0** ([LICENSE](LICENSE)), unlike the rest of this repository (AGPL-3.0), so that any
server or tool can implement it.

| Schema | Purpose |
|---|---|
| [`v1/observation`](v1/observation.schema.json) | What a collector reports (plug-in SDK, remote probes) |
| [`v1/device-signature`](v1/device-signature.schema.json) | How a kind of device looks, without identifying one |
| [`v1/lab-profile`](v1/lab-profile.schema.json) | The only summary that can be shared with the community, opt-in |

Status: v1.0 draft (2026-12-06), validated against JSON Schema 2020-12. Design: [docs/MODEL.md](../docs/MODEL.md).
