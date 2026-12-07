"""Accounts and sessions (THREAT-MODEL.md §4.2).

- The first account can only be created with the one-time setup code from the container log.
- Passwords: Argon2id. Sessions: random token in an HttpOnly, SameSite=Strict cookie; only its hash is stored.
- Logins are rate limited per client address.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import deque
from datetime import timedelta
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from .model.store import SessionRow, User, now

COOKIE = "scavenger_session"
IDLE = timedelta(days=14)
ABSOLUTE = timedelta(days=60)
_hasher = PasswordHasher()  # Argon2id with the library's current recommended parameters
_turn = threading.BoundedSemaphore(2)  # each check takes 64 MB of memory, so never many at once


class SetupCode:
    """The one-time code printed in the log. Deleted once the first account exists."""

    def __init__(self, data_dir: Path):
        self.path = data_dir / "setup-code"

    def get_or_create(self) -> str:
        if self.path.exists():
            return self.path.read_text().strip()
        code = secrets.token_urlsafe(9)  # 12 characters, easy to type from a log
        self.path.touch(mode=0o600)
        self.path.write_text(code + "\n")
        return code

    def check(self, given: str) -> bool:
        return self.path.exists() and secrets.compare_digest(given.strip().encode(), self.get_or_create().encode())

    def consume(self) -> None:
        self.path.unlink(missing_ok=True)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, sessions: sessionmaker[Session]):
        self.sessions = sessions

    def has_users(self) -> bool:
        with self.sessions() as s:
            return bool(s.scalar(select(func.count()).select_from(User)))

    def create(self, name: str, username: str, password: str) -> User:
        with self.sessions.begin() as s:
            user = User(name=name, username=username.lower(), password_hash=_hasher.hash(password))
            s.add(user)
        return user

    def verify(self, username: str, password: str) -> User | None:
        with _turn, self.sessions.begin() as s:
            user = s.scalars(select(User).where(User.username == username.strip().lower())).first()
            if user is None:
                _hasher.hash(password)  # same work either way: don't reveal which usernames exist
                return None
            try:
                _hasher.verify(user.password_hash, password)
            except (VerificationError, InvalidHashError):
                return None
            if _hasher.check_needs_rehash(user.password_hash):
                user.password_hash = _hasher.hash(password)
            return user

    def set_password(self, user_id: str, password: str) -> None:
        hashed = _hasher.hash(password)
        with self.sessions.begin() as s:
            s.get(User, user_id).password_hash = hashed

    def session_count(self, user_id: str) -> int:
        with self.sessions() as s:
            return s.scalar(select(func.count()).select_from(SessionRow).where(
                SessionRow.user_id == user_id, SessionRow.last_seen > now() - IDLE,
                SessionRow.created_at > now() - ABSOLUTE)) or 0

    def end_others(self, user_id: str, token: str | None) -> None:
        """Sign out everywhere but here."""
        with self.sessions.begin() as s:
            s.execute(delete(SessionRow).where(SessionRow.user_id == user_id,
                                               SessionRow.token_hash != _hash_token(token or "")))

    def prune(self) -> None:
        with self.sessions.begin() as s:
            s.execute(delete(SessionRow).where((SessionRow.last_seen < now() - IDLE)
                                               | (SessionRow.created_at < now() - ABSOLUTE)))

    def start_session(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        with self.sessions.begin() as s:
            s.add(SessionRow(token_hash=_hash_token(token), user_id=user_id))
        return token

    def user_for(self, token: str | None) -> User | None:
        if not token:
            return None
        with self.sessions.begin() as s:
            row = s.get(SessionRow, _hash_token(token))
            if row is None:
                return None
            t = now()
            if t - row.last_seen > IDLE or t - row.created_at > ABSOLUTE:
                s.delete(row)
                return None
            if t - row.last_seen > timedelta(minutes=5):
                row.last_seen = t
            return s.get(User, row.user_id)

    def end_session(self, token: str | None) -> None:
        if token:
            with self.sessions.begin() as s:
                row = s.get(SessionRow, _hash_token(token))
                if row:
                    s.delete(row)


class RateLimiter:
    """At most `limit` tries per `window` seconds per key (client address). A try counts before it's checked, so many
    at once get no further than many in a row; getting it right clears the count."""

    MAX_KEYS = 10_000

    def __init__(self, limit: int = 5, window: float = 60.0):
        self.limit, self.window = limit, window
        self.tries: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def attempt(self, key: str) -> bool:
        t = time.monotonic()
        with self._lock:
            if len(self.tries) >= self.MAX_KEYS:
                self.tries = {k: q for k, q in self.tries.items() if q and t - q[-1] <= self.window}
            q = self.tries.setdefault(key, deque())
            while q and t - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(t)
            return True

    def reset(self, key: str) -> None:
        with self._lock:
            self.tries.pop(key, None)


def password_problem(password: str) -> str | None:
    if len(password) < 10:
        return "Use at least 10 characters."
    if len(password) > 256:
        return "That password is too long."
    return None
