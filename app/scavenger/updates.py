"""Which version is running, and whether a newer one is published.

Scavenger doesn't contact the internet on its own: it looks only when the user asks, or once a day if they switch
that on. A check is one plain download of the public changelog; nothing about this installation is sent.
It never updates itself: the container can't change its own image, by design.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.orm import Session, sessionmaker

from . import __version__
from .model.observations import clean_text
from .model.store import Setting, now

log = logging.getLogger("scavenger.updates")
URL = "https://raw.githubusercontent.com/alexcfer2/project-scavenger/main/CHANGELOG.md"
KEY = "updates"
EVERY = timedelta(days=1)
MAX_BYTES = 256 * 1024
_VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}")
_HEADING = re.compile(r"^## v?(\d{1,4}\.\d{1,4}\.\d{1,4})(?:\s+-\s+(\d{4}-\d{2}-\d{2}))?\s*$")


class UpdateError(RuntimeError):
    pass


def number(version: str) -> tuple[int, ...]:
    m = _VERSION.match(version)
    return tuple(int(x) for x in m.group().split(".")) if m else (0, 0, 0)


def parse(text: str) -> list[dict]:
    """Released versions in the changelog, newest first."""
    out: list[dict] = []
    for line in text.splitlines()[:5000]:
        if m := _HEADING.match(line):
            out.append({"version": m.group(1), "date": m.group(2), "changes": []})
        elif line.startswith("## "):
            break  # a heading we don't understand: don't pin its bullets on the version above
        elif out and line.startswith("- ") and len(out[-1]["changes"]) < 30:
            out[-1]["changes"].append(clean_text(line[2:], 300))
    return sorted(out[:200], key=lambda r: number(r["version"]), reverse=True)


class Updates:
    def __init__(self, sessions: sessionmaker[Session], transport: httpx.BaseTransport | None = None,
                 running: str = __version__):
        self.sessions, self.transport, self.running = sessions, transport, running

    def _load(self) -> dict:
        with self.sessions() as s:
            row = s.get(Setting, KEY)
            return dict(row.value or {}) if row else {}

    def _save(self, **changes: object) -> None:
        with self.sessions.begin() as s:
            row = s.get(Setting, KEY) or Setting(key=KEY, value={})
            row.value = {**(row.value or {}), **changes}
            s.add(row)

    def status(self) -> dict:
        st = self._load()
        releases = st.get("releases", [])
        latest = releases[0]["version"] if releases else None
        state = "unknown"
        if latest:
            here, there = number(self.running), number(latest)
            state = "update" if there > here else "ahead" if there < here else "current"
        return {"running": self.running, "latest": latest, "state": state, "auto": bool(st.get("auto")),
                "checked_at": st.get("checked_at"), "error": st.get("error"),
                "new": [r for r in releases if number(r["version"]) > number(self.running)][:5]}

    def set_auto(self, on: bool) -> None:
        self._save(auto=on)

    def check(self) -> None:
        """Look once. A failure is recorded and keeps the last known answer."""
        try:
            releases = parse(self._fetch())
            if not releases:
                raise UpdateError("The published version list couldn't be read.")
        except UpdateError as e:
            log.info("update check failed: %s", e)
            self._save(error=str(e), tried_at=now().isoformat())
            return
        t = now().isoformat()
        self._save(releases=releases[:20], checked_at=t, tried_at=t, error=None)

    def _fetch(self) -> str:
        try:
            with httpx.Client(timeout=10.0, follow_redirects=False, transport=self.transport,
                              headers={"User-Agent": "Scavenger"}) as c, c.stream("GET", URL) as r:
                if r.status_code != 200:
                    raise UpdateError(f"GitHub answered {r.status_code}. Try again later.")
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise UpdateError("The published version list couldn't be read.")
        except httpx.HTTPError as e:
            raise UpdateError("Couldn't reach GitHub to check.") from e
        return body.decode("utf-8", "replace")

    def due(self, at: datetime | None = None) -> bool:
        st = self._load()
        if not st.get("auto"):
            return False
        tried = st.get("tried_at")  # survives restarts, so restarting doesn't mean another check
        return tried is None or (at or datetime.now(UTC)) - datetime.fromisoformat(tried) >= EVERY

    async def schedule(self) -> None:
        while True:
            try:
                if await asyncio.to_thread(self.due):
                    await asyncio.to_thread(self.check)
            except Exception as e:  # noqa: BLE001  never let this stop Scavenger
                log.warning("update check failed: %s", e)
            await asyncio.sleep(1800)
