"""Your account, the secure address, and backups."""

import os
import signal
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import backup
from .auth import COOKIE, Accounts, RateLimiter, SetupCode, password_problem
from .discovery.scan import Scanner
from .model.store import Setting, User, now
from .vault import Vault

Secret = Annotated[str, Field(min_length=1, max_length=256)]


class PasswordIn(BaseModel):
    current: Secret
    new: Secret


class HttpsIn(BaseModel):
    only: bool


class BackupIn(BaseModel):
    password: Secret
    passphrase: Secret


class RestoreIn(BaseModel):
    passphrase: Secret
    password: str = Field(default="", max_length=256)
    code: str = Field(default="", max_length=64)


def restart() -> None:
    """Stop; Docker starts it again (restart: unless-stopped)."""
    for wait, stop in ((1.0, lambda: os.kill(os.getpid(), signal.SIGTERM)), (15.0, lambda: os._exit(0))):
        t = threading.Timer(wait, stop)
        t.daemon = True
        t.start()


def add_routes(app: FastAPI, scanner: Scanner, accounts: Accounts, limiter: RateLimiter, setup: SetupCode,
               vault: Vault | None, secure: dict, client: Callable, current_user: Callable, set_cookie: Callable,
               again: Callable[[], None] = restart) -> None:
    sessions, data_dir = scanner.engine.sessions, scanner.config.data_dir
    upload = data_dir / "upload.tmp"
    Me = Annotated[User, Depends(current_user)]
    Token = Annotated[str | None, Cookie(alias=COOKIE)]

    def prove(request: Request, user: User, password: str) -> None:
        if not limiter.attempt(client(request)):
            raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
        if accounts.verify(user.username, password) is None:
            raise HTTPException(403, "That isn't your password.")
        limiter.reset(client(request))

    def setting(key: str) -> dict:
        with sessions() as s:
            row = s.get(Setting, key)
            return dict(row.value) if row else {}

    def remember(key: str, value: dict) -> None:
        with sessions.begin() as s:
            s.merge(Setting(key=key, value=value))

    @app.get("/api/v1/security")
    def status(request: Request, user: Me) -> dict:
        return {"username": user.username, "secure": request.url.scheme == "https", "https_port": secure["port"],
                "https_only": secure["only"], "signed_in": accounts.session_count(user.id),
                "last_backup": setting("backup").get("at")}

    @app.post("/api/v1/security/password")
    def change_password(body: PasswordIn, request: Request, user: Me, token: Token = None) -> dict:
        prove(request, user, body.current)
        if problem := password_problem(body.new):
            raise HTTPException(422, problem)
        accounts.set_password(user.id, body.new)
        accounts.end_others(user.id, token)
        return status(request, user)

    @app.post("/api/v1/security/signout-others")
    def signout_others(request: Request, user: Me, token: Token = None) -> dict:
        accounts.end_others(user.id, token)
        return status(request, user)

    @app.post("/api/v1/security/https")
    def https_only(body: HttpsIn, request: Request, response: Response, user: Me, token: Token = None) -> dict:
        if body.only and request.url.scheme != "https":
            raise HTTPException(400, "Open the secure address first, to be sure it works for you.")
        remember("security", {"https_only": body.only})
        secure["only"] = body.only
        set_cookie(request, response, token)  # from now on, only ever sent encrypted
        return status(request, user)

    # ---- backups
    @app.post("/api/v1/backup")
    def make(body: BackupIn, request: Request, user: Me) -> Response:
        prove(request, user, body.password)
        if len(body.passphrase) < backup.MIN_PASSPHRASE:
            raise HTTPException(422, f"Use at least {backup.MIN_PASSPHRASE} characters for the passphrase.")
        if vault is None:
            raise HTTPException(503, "Credential storage isn't available.")
        try:
            data = backup.create(data_dir, vault, body.passphrase)
        except backup.BackupError as e:
            raise HTTPException(400, str(e)) from e
        remember("backup", {"at": now().isoformat()})
        name = f"scavenger-{datetime.now(UTC):%Y-%m-%d}.scavenger"
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def may_restore(request: Request, token: str | None, code: str) -> User | None:
        """The owner; or, before there is one, whoever has the setup code. Nothing is read from anyone else."""
        user = accounts.user_for(token)
        if user is not None:
            return user
        if accounts.has_users():
            raise HTTPException(401, "Please sign in.")
        if not limiter.attempt(client(request)):
            raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
        if not setup.check(code):
            raise HTTPException(403, "That setup code isn't right. Copy it from the container log.")
        limiter.reset(client(request))
        return None

    @app.post("/api/v1/backup/upload")
    async def receive(request: Request, token: Token = None, x_setup_code: Annotated[str, Header()] = "") -> dict:
        may_restore(request, token, x_setup_code)
        size = 0
        with os.fdopen(os.open(upload, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > backup.MAX_FILE:
                    break
                f.write(chunk)
        if size > backup.MAX_FILE:
            upload.unlink(missing_ok=True)
            raise HTTPException(413, "That file is too big to be a Scavenger backup.")
        return {"bytes": size}

    @app.post("/api/v1/backup/restore")
    def restore(body: RestoreIn, request: Request, token: Token = None) -> dict:
        user = may_restore(request, token, body.code)
        if user is not None:
            prove(request, user, body.password)
        if vault is None or not upload.exists():
            raise HTTPException(400, "Choose a backup file first.")
        try:
            found = backup.prepare(upload.read_bytes(), body.passphrase, data_dir, vault)
        except backup.BackupError as e:
            raise HTTPException(400, str(e)) from e
        upload.unlink(missing_ok=True)
        again()
        return found
