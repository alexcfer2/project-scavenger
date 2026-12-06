# ChatGPT review of STACK-REVIEW.md (2026-12-06) — PARTIAL

Received via the founder. **Text ends mid-S3**: S4–S8 details, risks and answers to questions 1–6 are missing.
Stored verbatim below.

---

## 1. Executive assessment

The proposed technology stack is broadly appropriate for Scavenger's intended audience, deployment model, contributor community and maintainer capacity.

I recommend retaining most of the proposed stack, with changes primarily aimed at reducing initial complexity, improving security boundaries and ensuring that the underlying data model can accommodate increasingly sophisticated discovery mechanisms.

The most important architectural principle should be:

**Scavenger is an evidence-driven network inventory and topology reconciliation engine, not simply a network scanner with a graph interface.**

Discovery mechanisms will evolve, and individual technologies can be replaced. The evidence model, identity resolution, topology representation and reconciliation engine will be significantly harder to change once users and third-party collectors depend on them.

These deserve greater architectural attention than the individual scanning libraries.

## 2. Decision summary

| Decision | Verdict | Recommendation |
|---|---|---|
| S1 — Backend language | Agree | Python |
| S2 — Web framework | Agree | FastAPI |
| S3 — Database | Agree with changes | SQLite only initially |
| S4 — Scanning engine | Agree with changes | Native basic discovery, bounded execution, optional external tools |
| S5 — Scheduler | Agree with changes | Persistent scheduling and execution lifecycle |
| S6 — Frontend | Agree | React + TypeScript + React Flow + ELK.js, subject to benchmark |
| S7 — Collector plug-ins | Agree with changes | Versioned, streaming observation SDK |
| S8 — Packaging and quality | Agree with changes | Debian slim, simulated and real virtual network testing |

## 3. Detailed decision review

### S1 — Backend language: Python

**Verdict: Agree.**

Python provides the best overall balance between development speed, networking library availability, accessibility to contributors and AI-assisted maintenance. Go would likely offer a smaller runtime footprint and more predictable concurrency, but those advantages are not sufficient to outweigh Python's ecosystem for heterogeneous network integrations. The workload should predominantly be I/O-bound, provided that packet processing, concurrency and database writes are properly controlled. Retain Python, but avoid making Python-specific objects part of the permanent collector protocol.

Additional recommendations:

- Use `pyproject.toml` and `uv` for dependency management and reproducible builds.
- Select a supported Python version based on actual dependency compatibility.
- Use optional dependency groups for integrations with significant dependencies.
- Do not assume Python can meet the 512 MB requirement without benchmarking.
- Avoid loading every collector and its dependencies at startup.

### S2 — Web framework: FastAPI

**Verdict: Agree.**

FastAPI is appropriate for an API-first application with an interactive frontend and remote probes. Django's integrated authentication, administration and ORM are attractive, but much of its broader framework functionality is unnecessary for this product. FastAPI also provides a convenient foundation for documented APIs and generated TypeScript clients. However, authentication, authorization, session management and application lifecycle management must be explicitly designed rather than treated as incidental framework functionality.

Additional recommendations:

- Serve frontend and API from the same origin.
- Generate frontend API types from OpenAPI.
- Use Server-Sent Events for scan progress and status updates initially.
- Version the public API independently from the application version.
- Keep discovery and reconciliation business logic independent of FastAPI.
- Run a single application worker initially to prevent duplicate schedulers and listeners.

### S3 — Database: SQLite and PostgreSQL

**Verdict: Agree with changes.**

Use SQLite in WAL mode as the only officially supported database for the initial release. Supporting PostgreSQL immediately introduces additional testing, migration and operational complexity without addressing a demonstrated requirement. SQLAlchemy and Alembic remain reasonable choices, but PostgreSQL portability should be an architectural preference rather than an initial product commitment. A graph database is unnecessary for the expected network sizes.

The database design should distinguish:

- Immutable or append-oriented observations.
- Resolved network entities.
- Relationships between entities.
- Current materialized actual topology

*(text ends here)*
