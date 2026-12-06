# Contributing to Scavenger

Thanks for your interest. Scavenger is at the design stage; see [docs/CONCEPT.md](docs/CONCEPT.md) and
[docs/STACK-DECISION.md](docs/STACK-DECISION.md) before proposing code.

## Licence and Contributor License Agreement

Scavenger is licensed under the [GNU AGPL-3.0](LICENSE); the [`schema/`](schema/) folder is Apache-2.0.

Before your first pull request can be merged, you need to accept the
**[Contributor License Agreement](CLA.md)**. A bot asks you on your first pull request; you reply with one
comment. You keep the copyright to your work. The CLA lets the project owner use contributions under the
project's open-source licences and also under other terms, for example in related services of the project.

Contributions are accepted through pull requests on GitHub.

## Ground rules

- Scavenger is **read-only**: no collector may change a device, service or configuration.
- No vulnerability scanning, OS fingerprinting or credential guessing.
- Tests and fixtures use made-up networks only: never real IPs, MACs or hostnames from your own network.
- Never commit credentials or tokens.
