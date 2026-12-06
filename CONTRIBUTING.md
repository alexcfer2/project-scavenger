# Contributing to Scavenger

Thanks for your interest. Scavenger is at the design stage; see [docs/CONCEPT.md](docs/CONCEPT.md) and
[docs/STACK-DECISION.md](docs/STACK-DECISION.md) before proposing code.

## Licence and sign-off

Scavenger is licensed under the [GNU AGPL-3.0](LICENSE). Contributions are accepted under the same licence.

Every commit must carry a **Developer Certificate of Origin** sign-off ([developercertificate.org](https://developercertificate.org)),
certifying that you wrote the change or have the right to submit it:

```
git commit -s -m "Your message"
```

This adds `Signed-off-by: Your Name <you@example.com>` to the commit.

## Ground rules

- Scavenger is **read-only**: no collector may change a device, service or configuration.
- No vulnerability scanning, OS fingerprinting or credential guessing.
- Tests and fixtures use made-up networks only: never real IPs, MACs or hostnames from your own network.
- Never commit credentials or tokens.
