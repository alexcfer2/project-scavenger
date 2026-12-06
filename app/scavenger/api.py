"""HTTP API (M2: read-only results + trigger a scan). The web UI (M3) is built on the same API.

Until accounts exist (M3), every call needs the setup code printed in the container log
(THREAT-MODEL.md §4.2): `Authorization: Bearer <setup code>`.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from .discovery.scan import Scanner
from .model.graph import build_graph
from .model.store import Coverage, Run

_bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def load_or_create_setup_code(data_dir: Path) -> str:
    path = data_dir / "setup-code"
    if path.exists():
        return path.read_text().strip()
    code = secrets.token_urlsafe(18)
    path.touch(mode=0o600)
    path.write_text(code + "\n")
    return code


def create_app(scanner: Scanner, setup_code: str) -> FastAPI:
    app = FastAPI(title="Scavenger", version="0.1.0", docs_url=None, redoc_url=None)
    sessions = scanner.engine.sessions

    def auth(creds: Credentials) -> None:
        if creds is None or not secrets.compare_digest(creds.credentials.encode(), setup_code.encode()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Setup code required",
                                headers={"WWW-Authenticate": "Bearer"})

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # noqa: ANN001, ANN202
        resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/api/v1/status", dependencies=[Depends(auth)])
    def get_status() -> dict:
        st = scanner.status
        return {"running": st.running, "last_run": st.last_run, "last_started": st.last_started,
                "last_finished": st.last_finished, "next_run": st.next_run,
                "devices_found": st.devices_found, "segments": st.segments, "notes": st.notes}

    @app.get("/api/v1/graph", dependencies=[Depends(auth)])
    def get_graph() -> dict:
        with sessions.begin() as s:
            return build_graph(s)

    @app.get("/api/v1/runs", dependencies=[Depends(auth)])
    def get_runs() -> list[dict]:
        with sessions() as s:
            runs = s.scalars(select(Run).order_by(Run.started_at.desc()).limit(20)).all()
            out = []
            for r in runs:
                cov = s.scalars(select(Coverage).where(Coverage.run_id == r.id)).all()
                out.append({"id": r.id, "started_at": r.started_at, "finished_at": r.finished_at,
                            "coverage": [{"scope": c.scope, "method": c.method, "status": c.status} for c in cov]})
            return out

    @app.post("/api/v1/scans", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(auth)])
    def start_scan() -> dict:
        if scanner.status.running:
            return {"started": False, "reason": "A scan is already running."}
        scanner.trigger()
        return {"started": True}

    return app
