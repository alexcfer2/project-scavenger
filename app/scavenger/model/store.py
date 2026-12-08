"""Storage: SQLite (WAL) through SQLAlchemy 2. Internal tables, not public schema (docs/MODEL.md §9).

Facts and relationships are stored as intervals (first_seen .. last_seen); a repeat only extends one.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    """Stores UTC; always returns timezone-aware UTC datetimes (SQLite has no timezone support)."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):  # noqa: ANN001, ANN201
        return None if value is None else value.replace(tzinfo=UTC)


def now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Coverage(Base):
    """What a method did for a scope in a run (docs/MODEL.md §4)."""

    __tablename__ = "coverage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    scope: Mapped[str] = mapped_column(String(128))
    method: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))  # ok|partial|failed|not_configured|unauthorized|not_possible
    establishes: Mapped[list[Any]] = mapped_column(default=list)
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    __table_args__ = (Index("ix_coverage_scope", "scope", "at"),)


class Entity(Base):
    __tablename__ = "entities"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    type: Mapped[str] = mapped_column(String(16))  # device|guest|container|service|network|subnet|site
    provisional: Mapped[bool] = mapped_column(Boolean, default=True)
    merged_into: Mapped[str | None] = mapped_column(String(36))
    label: Mapped[str | None] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(32), default="unknown")
    category_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    category_reason: Mapped[str] = mapped_column(String(256), default="")
    user_category: Mapped[str | None] = mapped_column(String(32))  # what the user said it is: always wins
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class IdentifierRow(Base):
    __tablename__ = "identifiers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id"))
    type: Mapped[str] = mapped_column(String(32))
    value: Mapped[str] = mapped_column(String(256))
    scope: Mapped[str] = mapped_column(String(128), default="")
    strength: Mapped[str] = mapped_column(String(16))
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(64))
    __table_args__ = (Index("ix_ident_lookup", "type", "value", "scope", "active"),)


class Fact(Base):
    __tablename__ = "facts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("entities.id"))
    kind: Mapped[str] = mapped_column(String(32))
    key: Mapped[str] = mapped_column(String(128))  # what the fact is about, e.g. "tcp/22" or "address"
    value: Mapped[dict[str, Any]] = mapped_column(default=dict)
    scope: Mapped[str] = mapped_column(String(128))
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    last_run: Mapped[str] = mapped_column(String(64))
    times_seen: Mapped[int] = mapped_column(Integer, default=1)
    sources: Mapped[list[Any]] = mapped_column(default=list)
    open: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (Index("ix_fact_entity", "entity_id", "kind", "key", "open"),)


class Relationship(Base):
    __tablename__ = "relationships"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(32))  # HOSTS|EXPOSES|ATTACHED_TO|...
    src: Mapped[str] = mapped_column(ForeignKey("entities.id"))
    dst: Mapped[str] = mapped_column(ForeignKey("entities.id"))
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    sources: Mapped[list[Any]] = mapped_column(default=list)
    open: Mapped[bool] = mapped_column(Boolean, default=True)


class Decision(Base):
    """Identity decisions: merges and splits, by a rule or the user; reversible (docs/MODEL.md §2)."""

    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # merge|split
    entities: Mapped[list[Any]] = mapped_column(default=list)
    by: Mapped[str] = mapped_column(String(64))  # "rule:<name>" or "user:<id>"
    reason: Mapped[str] = mapped_column(String(256))
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    reverted: Mapped[bool] = mapped_column(Boolean, default=False)


class Ambiguity(Base):
    __tablename__ = "ambiguities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    observation: Mapped[dict[str, Any]] = mapped_column(default=dict)
    candidates: Mapped[list[Any]] = mapped_column(default=list)
    at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)


class LearnedSignature(Base):
    """Local learning (MODEL.md §7): when the user says what a device is, its signature (maker + open ports)
    is remembered, so devices that look the same are recognised too. Never leaves this instance."""

    __tablename__ = "learned_signatures"
    key: Mapped[str] = mapped_column(String(256), primary_key=True)  # "oui=..;ports=.."
    category: Mapped[str] = mapped_column(String(32))
    example: Mapped[str] = mapped_column(String(128))  # the device it was learned from, for the explanation
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80))
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class SessionRow(Base):
    """Login sessions. Only a hash of the token is stored."""

    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(default=dict)


class ApiKey(Base):
    """A key for another program (Home Assistant) to read alerts. Only its hash is stored."""

    __tablename__ = "api_keys"
    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(String(40))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    last_used: Mapped[datetime | None] = mapped_column(UTCDateTime())


class PingBucket(Base):
    """A quarter of an hour of pings to one device."""

    __tablename__ = "pings"
    entity_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime(), primary_key=True)
    sent: Mapped[int] = mapped_column(Integer, default=0)
    got: Mapped[int] = mapped_column(Integer, default=0)
    total_ms: Mapped[float] = mapped_column(Float, default=0.0)
    worst_ms: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (Index("ix_ping_at", "at"),)


class SpeedTest(Base):
    __tablename__ = "speed_tests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # "device": a browser to Scavenger; "internet"
    entity_id: Mapped[str | None] = mapped_column(String(36))
    at: Mapped[datetime] = mapped_column(UTCDateTime())
    down: Mapped[float] = mapped_column(Float)  # Mbit/s
    up: Mapped[float] = mapped_column(Float)
    ping: Mapped[float] = mapped_column(Float)  # ms


class Integration(Base):
    """A connected system (router, hypervisor). Credentials are encrypted (secrets.py); never returned by the API."""

    __tablename__ = "integrations"
    kind: Mapped[str] = mapped_column(String(32), primary_key=True)  # one per kind for now: "opnsense"
    url: Mapped[str] = mapped_column(String(256))
    secret: Mapped[str] = mapped_column(String(2048))  # encrypted JSON
    cert_pem: Mapped[str | None] = mapped_column(String(8192))  # pinned certificate (trust on first use)
    capabilities: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    error: Mapped[str | None] = mapped_column(String(512))
    state: Mapped[dict[str, Any] | None] = mapped_column(default=dict)  # what it last reported: networks, WAN


def open_store(url: str = "sqlite://") -> sessionmaker[Session]:
    """Open (and create) the database. File databases use WAL and a busy timeout."""
    if url == "sqlite://":  # in-memory (tests): one shared connection, or each would see an empty DB
        engine = create_engine(url, poolclass=StaticPool, connect_args={"check_same_thread": False})
    else:
        engine = create_engine(url)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _record) -> None:  # noqa: ANN001
            cur = dbapi_conn.cursor()
            if url != "sqlite://":
                cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    from . import design  # noqa: F401  registers the designs table
    Base.metadata.create_all(engine)
    _add_missing_columns(engine)
    return sessionmaker(engine, expire_on_commit=False)


def _add_missing_columns(engine) -> None:  # noqa: ANN001
    """Minimal forward migration until Alembic arrives: add new nullable columns to existing tables."""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing and col.nullable:
                    ddl = col.type.compile(dialect=engine.dialect)
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))
