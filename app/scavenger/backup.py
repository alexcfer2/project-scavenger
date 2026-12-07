"""Backups: everything Scavenger knows, in one file only your passphrase opens.

The file holds a copy of the database and the key to its stored credentials, encrypted together (Argon2id, AES-256-GCM).
Sign-in sessions are left out. Restoring checks the file completely first, re-encrypts the credentials with this
installation's own key, and takes effect at the next start; what was there before is kept as before-restore.db.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import sqlite3
import struct
import tempfile
import zlib
from datetime import UTC, datetime
from pathlib import Path

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import __version__
from .model.store import Base
from .updates import number
from .vault import Vault

log = logging.getLogger("scavenger.backup")
MAGIC = b"SCAVENGER-BACKUP-1\n"
MAX_FILE, MAX_DB = 100 * 1024 * 1024, 200 * 1024 * 1024
MIN_PASSPHRASE = 10
PENDING, BEFORE = "restore.db", "before-restore.db"


class BackupError(RuntimeError):
    pass


def _key(passphrase: str, salt: bytes) -> bytes:
    return hash_secret_raw(passphrase.encode(), salt, time_cost=3, memory_cost=65536, parallelism=1, hash_len=32,
                           type=Type.ID)


@contextlib.contextmanager
def _scratch(data_dir: Path):  # noqa: ANN202
    fd, name = tempfile.mkstemp(dir=data_dir, prefix="backup-", suffix=".tmp")
    os.close(fd)
    path = Path(name)
    try:
        yield path
    finally:
        for p in (path, *(Path(name + x) for x in ("-wal", "-shm", "-journal"))):
            p.unlink(missing_ok=True)


def create(data_dir: Path, vault: Vault, passphrase: str) -> bytes:
    with _scratch(data_dir) as copy:
        copy.unlink()
        live = sqlite3.connect(data_dir / "scavenger.db", timeout=10)
        try:
            live.execute("VACUUM INTO ?", (str(copy),))  # a consistent copy, while Scavenger keeps working
        finally:
            live.close()
        db = sqlite3.connect(copy)
        try:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("DELETE FROM sessions")
            db.commit()
        finally:
            db.close()
        data = copy.read_bytes()
    if len(data) > MAX_DB:
        raise BackupError("There's too much history to back up this way.")
    head = json.dumps({"version": __version__, "created": datetime.now(UTC).isoformat(),
                       "key": base64.b64encode(vault.master_key()).decode()}).encode()
    inner = struct.pack(">I", len(head)) + head + zlib.compress(data, 6)
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, inner, MAGIC)


def unlock(blob: bytes, passphrase: str) -> tuple[dict, bytes]:
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 48:
        raise BackupError("That isn't a Scavenger backup.")
    rest = blob[len(MAGIC):]
    try:
        inner = AESGCM(_key(passphrase, rest[:16])).decrypt(rest[16:28], rest[28:], MAGIC)
    except InvalidTag:
        raise BackupError("That passphrase doesn't open this backup, or the file is damaged.") from None
    try:
        size = struct.unpack(">I", inner[:4])[0]
        head = json.loads(inner[4:4 + size])
        unpack = zlib.decompressobj()
        data = unpack.decompress(inner[4 + size:], MAX_DB)
        if unpack.unconsumed_tail or not unpack.eof:
            raise ValueError
        head["key"] = base64.b64decode(head["key"])
        assert len(head["key"]) == 32
    except (ValueError, KeyError, TypeError, AssertionError, struct.error, zlib.error):
        raise BackupError("That backup is damaged.") from None
    return head, data


def prepare(blob: bytes, passphrase: str, data_dir: Path, vault: Vault) -> dict:
    """Check a backup from top to bottom and set it aside for the next start."""
    head, data = unlock(blob, passphrase)
    if number(str(head.get("version"))) > number(__version__):
        raise BackupError(f"That backup is from a newer Scavenger ({head['version']}). Update this one first.")
    with _scratch(data_dir) as path:
        path.write_bytes(data)
        db = sqlite3.connect(path)
        try:
            db.execute("PRAGMA journal_mode=DELETE")
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("That backup is damaged.")
            found = db.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            tables = {n for t, n in found if t == "table"}
            if any(t not in ("table", "index") for t, _ in found) or tables - set(Base.metadata.tables) \
                    or not {"users", "entities", "integrations"} <= tables:
                raise BackupError("That backup doesn't look like Scavenger's.")
            people = db.execute("SELECT count(*) FROM users").fetchone()[0]
            if not people:
                raise BackupError("That backup has no account in it.")
            for kind, secret in db.execute("SELECT kind, secret FROM integrations WHERE secret != ''").fetchall():
                try:
                    value = Vault.open_with(head["key"], secret, kind)
                except ValueError:
                    continue  # it couldn't be read before either: that connection will ask to be made again
                db.execute("UPDATE integrations SET secret = ? WHERE kind = ?", (vault.encrypt(value, kind), kind))
            if "sessions" in tables:
                db.execute("DELETE FROM sessions")
            db.commit()
            devices = db.execute("SELECT count(*) FROM entities WHERE merged_into IS NULL").fetchone()[0]
        except sqlite3.DatabaseError:
            raise BackupError("That backup is damaged.") from None
        finally:
            db.close()
        os.chmod(path, 0o600)
        os.replace(path, data_dir / PENDING)
    return {"created": head.get("created"), "devices": devices}


def apply_pending(data_dir: Path) -> bool:
    """At start, before the database is opened: put a restored one in place."""
    new, live = data_dir / PENDING, data_dir / "scavenger.db"
    if not new.exists():
        return False
    if live.exists():
        with contextlib.suppress(sqlite3.DatabaseError):
            old = sqlite3.connect(live)
            old.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            old.close()
        os.replace(live, data_dir / BEFORE)
    for x in ("-wal", "-shm"):
        Path(f"{live}{x}").unlink(missing_ok=True)
    os.replace(new, live)
    log.info("A backup was restored. What was here before is kept as %s.", BEFORE)
    return True
