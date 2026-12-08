"""HTTP API and the web app (THREAT-MODEL.md §4.2).

First run: the setup code from the container log claims the instance and creates the account; after that,
everything needs a signed-in session (HttpOnly, SameSite=Strict cookie).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import __version__, api_alerts, api_docker, api_health, api_nas, api_security, api_wireguard
from .auth import COOKIE, Accounts, RateLimiter, SetupCode, password_problem
from .discovery.scan import Scanner
from .integrations import cloudflare, nas, opnsense, proxmox, tailscale
from .limits import BodyLimit
from .model import apps as docker_apps
from .model import board as boards
from .model import design as designs
from .model import health as healths
from .model import public as publics
from .model import remote as remotes
from .model import storage, vpn
from .model.classify import CATEGORIES, apply_classification, learn_key, product, vendors_of, web_links
from .model.engine import live_entities
from .model.graph import build_graph, display_name
from .model.insights import (
    dismiss,
    dismissed,
    insights,
    network_details,
    network_ports,
    next_steps,
    router_state,
    summarise,
)
from .model.presence import presence
from .model.store import ApiKey, Coverage, Entity, Fact, IdentifierRow, Integration, Run, Setting, User, now
from .monitor import Monitor
from .updates import Updates
from .vault import Vault

WEB_DIR = Path(__file__).parent / "web"


class SetupIn(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    username: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._@-]+$")
    password: str = Field(min_length=1, max_length=256)


class OPNsenseIn(BaseModel):
    url: str = Field(min_length=1, max_length=200)
    key: str = Field(min_length=1, max_length=256)
    secret: str = Field(min_length=1, max_length=256)


class ProxmoxIn(BaseModel):
    url: str = Field(min_length=1, max_length=200)
    token_id: str = Field(min_length=3, max_length=200)
    secret: str = Field(min_length=1, max_length=256)


class TailscaleIn(BaseModel):
    client_id: str = Field(min_length=1, max_length=200)
    secret: str = Field(min_length=1, max_length=256)


class CloudflareIn(BaseModel):
    token: str = Field(min_length=1, max_length=400)
    account: str = Field(default="", max_length=400)


class TunnelMachine(BaseModel):
    entity_id: str | None = Field(default=None, max_length=36)
    slot: int = Field(default=0, ge=0, le=20)


class VersionPatch(BaseModel):
    auto: bool


class SameDevice(BaseModel):
    entity_id: str | None = Field(default=None, max_length=36)  # None: "it's none of these"


class DeviceIn(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    category: str | None = Field(default=None, max_length=32)


class DesignPatch(BaseModel):
    roles: dict[str, str] | None = None
    rules: dict[str, bool] | None = None


class DismissIn(BaseModel):
    rule: str = Field(max_length=80)
    state: str = Field(max_length=64)


class DesignAction(BaseModel):
    key: str = Field(max_length=120)
    action: str = Field(pattern=r"^(add|remove|update|done|ignore)$")


Mbit = Annotated[int, Field(ge=1, le=800000)]
Coord = Annotated[float, Field(ge=-100000, le=100000, allow_inf_nan=False)]


class Spot(BaseModel):
    x: Coord
    y: Coord


class BoardNetwork(Spot):
    id: str = Field(max_length=120)
    name: str = Field(default="", max_length=60)
    vlan: int | None = Field(default=None, ge=1, le=4094)
    role: str = Field(default="other", max_length=20)


class BoardItem(Spot):
    id: str = Field(max_length=60)
    name: str = Field(default="", max_length=60)
    category: str = Field(default="unknown", max_length=40)
    network: str | None = Field(default=None, max_length=120)
    status: str = Field(default="have", pattern=r"^(have|plan)$")


Port = Annotated[str, Field(pattern=r"^[1-9][0-9]?$")]


class SwitchPorts(BaseModel):
    count: int = Field(ge=1, le=64)
    ports: dict[str, str | None] = Field(default_factory=dict, max_length=64)
    speeds: dict[str, Mbit] | None = Field(default=None, max_length=64)


class BoardPorts(BaseModel):
    count: int = Field(ge=1, le=64)
    ports: dict[Port, str] = Field(default_factory=dict, max_length=64)


class BoardIn(BaseModel):
    version: int
    networks: list[BoardNetwork] = Field(max_length=100)
    items: list[BoardItem] = Field(max_length=2000)
    links: list[tuple[str, str] | tuple[str, str, Mbit]] = Field(max_length=4000)
    internet: Spot
    ports: dict[str, BoardPorts] = Field(default_factory=dict, max_length=500)


class DeviceExpect(BaseModel):
    expect: str = Field(pattern=r"^(present|offline_ok|none)$")


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


def hardware(s, entity_id: str) -> dict | None:  # noqa: ANN001
    """What a connected system says about its own hardware: the router's network cards, a hypervisor's CPU."""
    from .model.classify import signature
    if "gateway" in signature(s, entity_id)["roles"]:
        row = s.get(Integration, "opnsense")
        if row is None:
            return None
        st = row.state or {}
        wan = st.get("wan") or {}
        nics = [{"nic": wan.get("interface"), "network": "Internet (WAN)", "speed_mbit": wan.get("speed_mbit"),
                 "link": wan.get("link")}] if wan.get("interface") else []
        nics += [{"nic": n.get("interface"), "network": n.get("name"), "speed_mbit": n.get("speed_mbit"),
                  "link": n.get("link")} for n in st.get("networks", [])]
        return {"nics": nics, "system": st.get("system")}
    ident = s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == entity_id, IdentifierRow.active.is_(True),
                                                  IdentifierRow.type == "integration_id")).first()
    if box := storage.view(s, {"nodes": [{"id": entity_id}]}).get(entity_id):
        return {"system": {"model": box.get("model"), "product": "DSM", "version": box.get("version"),
                           "temperature": box.get("temperature"), "update": box.get("update")},
                "nics": [{"nic": p["nic"], "network": "", "speed_mbit": p["speed_mbit"],
                          "link": "up" if p["used"] else "down"} for p in box.get("ports", [])],
                "volumes": box.get("volumes", []), "pools": box.get("pools", []), "disks": box.get("disks", []),
                "error": box["error"]}
    row = s.get(Integration, "proxmox")
    if ident and row and ident.value.startswith("pve-node/"):
        info = (row.state or {}).get("node_info", {}).get(ident.value.split("/", 1)[1])
        return {"system": info} if info else None
    return None


def device_design(s, entity_id: str) -> dict | None:  # noqa: ANN001
    """How this device appears in the design: expected or not, and switch ports if it's a switch."""
    from .model import design as designs
    d = designs.current(s)
    if d is None:
        return None
    data = d.data or {}
    spec = next((v for k, v in data.get("devices", {}).items() if designs._resolve(s, k) == entity_id), None)
    ports = data.get("ports", {}).get(entity_id)
    return {"expect": (spec or {}).get("expect", "none"), "ports": ports}


def hosted_guests(s, host_id: str) -> list[dict]:  # noqa: ANN001
    """Every VM and container Proxmox lists on this host, running or not (stopped ones aren't on the map)."""
    ident = s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == host_id, IdentifierRow.active.is_(True),
                                                  IdentifierRow.type == "integration_id")).first()
    row = s.get(Integration, "proxmox")
    if ident is None or row is None or not ident.value.startswith("pve-node/"):
        return []
    node = ident.value.split("/", 1)[1]
    guests = [g for g in (row.state or {}).get("guests", []) if g.get("node") == node]
    return sorted(guests, key=lambda g: (g.get("status") != "running", str(g.get("name"))))


def create_app(scanner: Scanner, setup: SetupCode, web_dir: Path = WEB_DIR, vault: Vault | None = None,
               opnsense_transport=None, proxmox_transport=None, tailscale_transport=None,  # noqa: ANN001
               cloudflare_transport=None, docker_transport=None, nas_reader=nas.read, wireguard_transport=None,  # noqa: ANN001  (test hooks: httpx transports)
               updates: Updates | None = None, monitor: Monitor | None = None, https_port: int | None = None,
               again=api_security.restart) -> FastAPI:  # noqa: ANN001
    app = FastAPI(title="Scavenger", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    sessions = scanner.engine.sessions
    accounts = Accounts(sessions)
    updates = updates or Updates(sessions)
    monitor = monitor or Monitor(scanner.engine)
    limiter = RateLimiter()
    accounts.prune()
    with sessions() as s:
        row = s.get(Setting, "security")
        secure = {"port": https_port, "only": bool(row and row.value.get("https_only"))}
    app.state.secure = secure

    def client(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def current_user(scavenger_session: Annotated[str | None, Cookie()] = None) -> User:
        user = accounts.user_for(scavenger_session)
        if user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in.")
        return user

    signed_in = [Depends(current_user)]

    def set_cookie(request: Request, response: Response, token: str) -> None:
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=request.url.scheme == "https",
                            max_age=60 * 60 * 24 * 60, path="/")

    @app.middleware("http")
    async def guard(request: Request, call_next):  # noqa: ANN001, ANN202
        # If you asked for it: only the secure address. Not enforced if that isn't running, or nobody could get in.
        if secure["only"] and secure["port"] and request.url.scheme == "http" and request.url.path != "/healthz":
            if request.method == "GET" and not request.url.path.startswith("/api/"):
                return RedirectResponse(f"https://{request.url.hostname}:{secure['port']}/", 307)
            return JSONResponse({"detail": "Use the secure address."}, status_code=403)
        # State-changing requests must come from this site (with SameSite=Strict cookies, this stops CSRF).
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None:
            host = request.headers.get("host", "")
            if origin.split("://", 1)[-1] != host:
                return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
        resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        elif not request.url.path.startswith("/assets/"):
            resp.headers["Cache-Control"] = "no-cache"  # a new version shows up without reloading twice
        return resp

    app.add_middleware(BodyLimit)
    api_security.add_routes(app, scanner, accounts, limiter, setup, vault, secure, client, current_user, set_cookie,
                            again)

    # ---- health and session ---------------------------------------------------------------------------
    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/api/v1/session")
    def get_session(scavenger_session: Annotated[str | None, Cookie()] = None) -> dict:
        user = accounts.user_for(scavenger_session)
        return {"claimed": accounts.has_users(), "user": {"name": user.name} if user else None,
                "https_port": secure["port"]}

    @app.post("/api/v1/setup", status_code=201)
    def do_setup(body: SetupIn, request: Request, response: Response) -> dict:
        key = client(request)
        if accounts.has_users():
            raise HTTPException(409, "Scavenger is already set up. Sign in instead.")
        if not limiter.attempt(key):
            raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
        if not setup.check(body.code):
            raise HTTPException(403, "That setup code isn't right. Copy it from the container log.")
        if problem := password_problem(body.password):
            raise HTTPException(422, problem)
        user = accounts.create(body.name.strip(), body.username.strip(), body.password)
        setup.consume()
        limiter.reset(key)
        set_cookie(request, response, accounts.start_session(user.id))
        return {"name": user.name}

    @app.post("/api/v1/login")
    def login(body: LoginIn, request: Request, response: Response) -> dict:
        key = client(request)
        if not limiter.attempt(key):
            raise HTTPException(429, "Too many attempts. Wait a minute and try again.")
        user = accounts.verify(body.username, body.password)
        if user is None:
            raise HTTPException(401, "Wrong username or password.")
        limiter.reset(key)
        set_cookie(request, response, accounts.start_session(user.id))
        return {"name": user.name}

    @app.post("/api/v1/logout")
    def logout(response: Response, scavenger_session: Annotated[str | None, Cookie()] = None) -> dict:
        accounts.end_session(scavenger_session)
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    # ---- the network ----------------------------------------------------------------------------------
    def scan_status() -> dict:
        st = scanner.status
        return {"running": st.running, "last_run": st.last_run, "last_started": st.last_started,
                "last_finished": st.last_finished, "next_run": st.next_run,
                "devices_found": st.devices_found, "segments": st.segments, "notes": st.notes}

    def connected() -> set[str]:
        with sessions() as s:
            return set(s.scalars(select(Integration.kind)).all())

    def design_findings(s, graph: dict, summary: dict) -> dict:  # noqa: ANN001
        d = designs.current(s)
        if d is None:
            return {"exists": False}
        g = {**graph, "network_names": summary.get("network_details", [])}
        return {"exists": True, "version": d.version, "findings": designs.findings(s, g, d)}

    @app.get("/api/v1/home", dependencies=signed_in)
    def home() -> dict:
        version = updates.status()
        with sessions.begin() as s:
            graph = build_graph(s)
            summary = summarise(s, graph)
            design = design_findings(s, graph, summary)
            d = designs.current(s)
            apps = docker_apps.view(s, graph)
            for n in graph["nodes"]:
                n["apps"] = len(apps[n["id"]]["apps"]) if n["id"] in apps else 0
            public = publics.view(s, graph, summary["network_details"])
            docker_apps.name_doors(public, apps)
            connections = {}
            for r in s.scalars(select(Integration)).all():
                c = connections.setdefault(r.kind.split(":")[0], {"count": 0, "error": False})
                c["count"] += 1
                c["error"] = c["error"] or bool(r.error)
            if keys := s.scalars(select(ApiKey.id)).all():
                connections["homeassistant"] = {"count": len(keys), "error": False}
            steps = [st for st in next_steps(graph, connected(), bool(router_state(s).get("tailscale")),
                                                docker_apps.wireguard(apps))
                     if not (st["id"] == "design" and design["exists"])]
            for st in steps:
                if st["id"] == "design":
                    st["available"] = True
            return {"summary": summary, "insights": insights(s, graph), "next_steps": steps, "graph": graph,
                    "scan": scan_status(), "design": design,
                    "nics": network_ports(s, graph),
                    "drawn": d and boards.drawn(s, graph, summary["network_details"], d.data or {}),
                    "remote": remotes.view(s, graph, summary["network_details"]),
                    "public": public, "apps": apps, "connections": connections,
                    "nas": sorted(storage.view(s, graph)), "vpn": vpn.view(s, graph),
                    "dismissed": len(dismissed(s)),
                    "health": healths.view(s, graph) if monitor.settings()["ping"] else {},
                    "version": {"running": version["running"], "update": version["state"] == "update"}}

    @app.post("/api/v1/insights/dismiss", dependencies=signed_in)
    def dismiss_insight(body: DismissIn) -> dict:
        with sessions.begin() as s:
            dismiss(s, body.rule, body.state)
        return {"ok": True}

    @app.post("/api/v1/insights/restore", dependencies=signed_in)
    def restore_insights() -> dict:
        with sessions.begin() as s:
            dismiss(s, None, None)
        return {"ok": True}

    # ---- version -------------------------------------------------------------------------------------
    @app.get("/api/v1/version", dependencies=signed_in)
    def get_version() -> dict:
        return updates.status()

    @app.post("/api/v1/version/check", dependencies=signed_in)
    def check_version() -> dict:
        last = updates.status()["checked_at"]
        if last is None or (now() - datetime.fromisoformat(last)).total_seconds() > 30:
            updates.check()
        return updates.status()

    @app.patch("/api/v1/version", dependencies=signed_in)
    def set_version(body: VersionPatch) -> dict:
        updates.set_auto(body.auto)
        return updates.status()

    # ---- the design ----------------------------------------------------------------------------------
    def design_view(s) -> dict:  # noqa: ANN001
        d = designs.current(s)
        graph = build_graph(s)
        summary = summarise(s, graph)
        nets = summary.get("network_details", [])
        if d is None:
            return {"exists": False, "roles": list(designs.ROLES)}
        data = d.data or {}
        history = s.scalars(select(designs.Design).order_by(designs.Design.version.desc()).limit(10)).all()
        return {
            "exists": True, "version": d.version, "created_at": d.created_at, "roles": list(designs.ROLES),
            "networks": [{"scope": n["scope"], "name": n["name"] or n["subnet"], "subnet": n["subnet"],
                          "role": data.get("networks", {}).get(n["scope"], {}).get("role", "other")} for n in nets],
            "rules": [{"id": k, "title": v[0], "description": v[1], "enabled": bool(data.get("rules", {}).get(k))}
                      for k, v in designs.RULES.items()],
            "devices": len(data.get("devices", {})) + len(data.get("planned", {})),
            "findings": design_findings(s, graph, summary)["findings"],
            "history": [{"version": h.version, "created_at": h.created_at, "note": h.note} for h in history],
        }

    @app.get("/api/v1/design", dependencies=signed_in)
    def get_design() -> dict:
        with sessions.begin() as s:
            return design_view(s)

    @app.post("/api/v1/design/adopt", dependencies=signed_in)
    def adopt_design() -> dict:
        with sessions.begin() as s:
            graph = build_graph(s)
            designs.adopt(s, graph, summarise(s, graph))
            return design_view(s)

    def revise(s, note: str, fn) -> designs.Design:  # noqa: ANN001
        d = designs.current(s)
        if d is None:
            raise HTTPException(404, "Start your design first.")
        data = json.loads(json.dumps(d.data or {}))
        fn(data)
        return designs.save(s, data, note)

    def change(s, note: str, fn) -> dict:  # noqa: ANN001
        revise(s, note, fn)
        return design_view(s)

    @app.get("/api/v1/design/board", dependencies=signed_in)
    def get_board() -> dict:
        with sessions.begin() as s:
            d = designs.current(s)
            if d is None:
                raise HTTPException(404, "Start your design first.")
            return boards.view(s, build_graph(s), network_details(s), d.version, d.data or {})

    @app.put("/api/v1/design/board", dependencies=signed_in)
    def put_board(body: BoardIn) -> dict:
        with sessions.begin() as s:
            d = designs.current(s)
            if d is not None and d.version != body.version:
                raise HTTPException(409, "Your design was changed somewhere else since you opened it.")

            def apply(data: dict) -> None:
                try:
                    boards.apply(s, data, build_graph(s), network_details(s), body.model_dump())
                except boards.Invalid as e:
                    raise HTTPException(422, str(e)) from None
            return change(s, "Changed on the drawing board", apply)

    @app.patch("/api/v1/design", dependencies=signed_in)
    def patch_design(body: DesignPatch) -> dict:
        def apply(data: dict) -> None:
            for scope, role in (body.roles or {}).items():
                if role not in designs.ROLES:
                    raise HTTPException(422, "Unknown network role.")
                data.setdefault("networks", {}).setdefault(scope, {})["role"] = role
            for rule, on in (body.rules or {}).items():
                if rule not in designs.RULES:
                    raise HTTPException(422, "Unknown rule.")
                data.setdefault("rules", {})[rule] = bool(on)
        with sessions.begin() as s:
            return change(s, "Changed network roles or rules", apply)

    @app.post("/api/v1/design/act", dependencies=signed_in)
    def act_on_finding(body: DesignAction) -> dict:
        kind, _, eid = body.key.partition(":")
        with sessions.begin() as s:
            graph = build_graph(s)
            node = next((n for n in graph["nodes"] if n["id"] == eid), None)

            def apply(data: dict) -> None:
                devices = data.setdefault("devices", {})
                doors = {d["id"]: d for d in (publics.view(s, graph) or {"doors": []})["doors"]}
                if body.action != "ignore" and kind in ("public", "unprotected", "public-all", "nopublic"):
                    allowed = {"public": "add", "unprotected": "update", "public-all": "add", "nopublic": "remove"}
                    if body.action != allowed[kind] or (kind in ("public", "unprotected") and eid not in doors):
                        raise HTTPException(422, "That action doesn't apply here.")
                    meant = data.setdefault("public", {})
                    if kind == "nopublic":
                        meant.pop(eid, None)
                    else:
                        meant.update({k: designs.public_spec(d) for k, d in doors.items()
                                      if kind == "public-all" or k == eid})
                elif body.action == "done" and kind == "todo" and eid in data.get("planned", {}):
                    data["planned"][eid]["status"] = "have"
                elif body.action == "done" and kind == "build" and eid in data.get("networks", {}):
                    real = boards.match(data["networks"][eid], network_details(s), data["networks"])
                    if real is None:
                        raise HTTPException(422, "Scavenger can't see that network yet.")
                    boards.built(data, eid, real["scope"])
                elif body.action == "add" and kind == "network":
                    real = next((n for n in network_details(s) if n["scope"] == eid), None)
                    if real is None:
                        raise HTTPException(404, "No such network.")
                    data.setdefault("networks", {})[eid] = {"role": designs.guess_role(real)}
                elif body.action == "ignore":
                    data.setdefault("ignored", []).append(body.key)
                elif body.action == "add" and node:
                    devices[eid] = {"expect": "present", "network": (node.get("networks") or [None])[0],
                                    "name": node["name"], "category": node["category"]}
                elif body.action == "remove":
                    for k in [k for k in devices if k == eid or designs._resolve(s, k) == eid]:
                        del devices[k]
                elif body.action == "update" and node:
                    for k in [k for k in devices if k == eid or designs._resolve(s, k) == eid]:
                        devices[k]["network"] = (node.get("networks") or [None])[0]
                else:
                    raise HTTPException(422, "That action doesn't apply here.")
            notes = {"add": "Added a device", "remove": "Removed a device", "update": "Moved a device",
                     "done": "Finished a plan",
                     "ignore": "Ignored a difference"}
            return change(s, notes[body.action] + (f": {node['name']}" if node else ""), apply)

    @app.post("/api/v1/design/devices/{entity_id}", dependencies=signed_in)
    def expect_device(entity_id: str, body: DeviceExpect) -> dict:
        with sessions.begin() as s:
            graph = build_graph(s)
            node = next((n for n in graph["nodes"] if n["id"] == entity_id), None)
            if node is None:
                raise HTTPException(404, "No such device.")

            def apply(data: dict) -> None:
                devices = data.setdefault("devices", {})
                if body.expect == "none":
                    devices.pop(entity_id, None)
                else:
                    spec = devices.setdefault(entity_id, {"network": (node.get("networks") or [None])[0],
                                                          "name": node["name"], "category": node["category"]})
                    spec["expect"] = body.expect
            return change(s, f"Changed {node['name']} in the design", apply)

    @app.put("/api/v1/design/ports/{switch_id}", dependencies=signed_in)
    def set_ports(switch_id: str, body: SwitchPorts) -> dict:
        with sessions.begin() as s:
            def apply(data: dict) -> None:
                try:
                    # Only the ids are needed, and the whole graph takes a moment: people fill in ports quickly.
                    graph = {"nodes": [{"id": e.id} for e in live_entities(s)]} if "links" in data else build_graph(s)
                    boards.plug(s, data, graph, network_details(s), switch_id, body.count, body.ports, body.speeds)
                except boards.Invalid as e:
                    raise HTTPException(404, str(e)) from None
            return {"version": revise(s, "Changed switch ports", apply).version}

    # ---- integrations: OPNsense ---------------------------------------------------------------------
    def opnsense_status() -> dict:
        with sessions.begin() as s:
            row = s.get(Integration, "opnsense")
            graph = build_graph(s)
            gw = next((n for n in graph["nodes"] if n.get("gateway")), None)
            suggested = (gw or {}).get("web_url") or ""
            suggested = suggested.rstrip("/").replace(":443", "") if suggested.startswith("https://") else suggested
            if row is None:
                return {"connected": False, "suggested_url": suggested.rstrip("/"),
                        "capabilities": {k: {"privilege": v[1], "gives": v[2]}
                                         for k, v in opnsense.CAPABILITIES.items()}}
            return {"connected": True, "url": row.url, "suggested_url": suggested.rstrip("/"),
                    "fingerprint": opnsense.fingerprint(row.cert_pem) if row.cert_pem else None,
                    "cert_expires": opnsense.certificate_expiry(row.cert_pem) if row.cert_pem else None,
                    "capabilities": row.capabilities, "checked_at": row.checked_at, "error": row.error}

    @app.get("/api/v1/integrations/opnsense", dependencies=signed_in)
    def get_opnsense() -> dict:
        return opnsense_status()

    @app.post("/api/v1/integrations/opnsense", dependencies=signed_in)
    def connect_opnsense(body: OPNsenseIn) -> dict:
        if vault is None:
            raise HTTPException(503, "Credential storage isn't available.")
        try:
            client = opnsense.Client(body.url, body.key.strip(), body.secret.strip(), transport=opnsense_transport)
            try:
                check = client.check()
            finally:
                client.close()
        except opnsense.OPNsenseError as e:
            raise HTTPException(400, str(e)) from e
        if not check.any_ok:
            raise HTTPException(400, "OPNsense accepted the key, but it can't read anything yet. "
                                     "Give the user the privileges listed below.")
        caps = check.capabilities
        with sessions.begin() as s:
            row = s.get(Integration, "opnsense") or Integration(kind="opnsense")
            row.url, row.cert_pem, row.capabilities = client.url, check.cert_pem, caps
            row.secret = vault.encrypt({"key": body.key.strip(), "secret": body.secret.strip()}, "opnsense")
            row.checked_at, row.error = now(), None
            s.add(row)
        return opnsense_status()

    @app.post("/api/v1/integrations/opnsense/check", dependencies=signed_in)
    def recheck_opnsense() -> dict:
        """Check the permissions again with the stored key (after changing them in OPNsense)."""
        with sessions.begin() as s:
            row = s.get(Integration, "opnsense")
            if row is None or vault is None:
                raise HTTPException(404, "OPNsense isn't connected.")
            cred = vault.decrypt(row.secret, "opnsense")
            try:
                client = opnsense.Client(row.url, cred["key"], cred["secret"], cert_pem=row.cert_pem,
                                         transport=opnsense_transport)
                try:
                    row.capabilities = client.check().capabilities
                finally:
                    client.close()
                row.error = None
            except opnsense.OPNsenseError as e:
                row.error = str(e)
            row.checked_at = now()
        status = opnsense_status()
        if status.get("error"):
            raise HTTPException(400, status["error"])
        return status

    # ---- integrations: Proxmox ---------------------------------------------------------------------
    def proxmox_status() -> dict:
        with sessions.begin() as s:
            row = s.get(Integration, "proxmox")
            graph = build_graph(s)
            hv = next((n for n in graph["nodes"] if n["category"] == "hypervisor"), None)
            addr = None
            if hv:
                ip = s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == hv["id"],
                                                           IdentifierRow.type == "ipv4",
                                                           IdentifierRow.active.is_(True))).first()
                addr = f"https://{ip.value}:8006" if ip else None
            if row is None:
                return {"connected": False, "suggested_url": addr}
            state = row.state or {}
            guests = state.get("guests", [])
            return {"connected": True, "url": row.url, "suggested_url": addr,
                    "fingerprint": opnsense.fingerprint(row.cert_pem) if row.cert_pem else None,
                    "nodes": state.get("nodes", []), "guests": len(guests),
                    "running": sum(1 for g in guests if g.get("status") == "running"),
                    "checked_at": row.checked_at, "error": row.error}

    @app.get("/api/v1/integrations/proxmox", dependencies=signed_in)
    def get_proxmox() -> dict:
        return proxmox_status()

    @app.post("/api/v1/integrations/proxmox", dependencies=signed_in)
    def connect_proxmox(body: ProxmoxIn) -> dict:
        if vault is None:
            raise HTTPException(503, "Credential storage isn't available.")
        try:
            client = proxmox.Client(body.url, body.token_id, body.secret, transport=proxmox_transport)
            try:
                found = client.check()
            finally:
                client.close()
        except proxmox.ProxmoxError as e:
            raise HTTPException(400, str(e)) from e
        if not found["nodes"]:
            raise HTTPException(400, "The token works but can't see anything yet. Give the user and the token "
                                     "the PVEAuditor role on / (Datacenter → Permissions).")
        with sessions.begin() as s:
            row = s.get(Integration, "proxmox") or Integration(kind="proxmox")
            row.url, row.cert_pem, row.capabilities = client.url, client.cert_pem, found
            row.secret = vault.encrypt({"token_id": body.token_id.strip(), "secret": body.secret.strip()}, "proxmox")
            row.checked_at, row.error = now(), None
            s.add(row)
        scanner.trigger()  # show the VMs and containers straight away
        return proxmox_status()

    @app.post("/api/v1/integrations/proxmox/check", dependencies=signed_in)
    def recheck_proxmox() -> dict:
        """Check again with the stored token (after fixing permissions in Proxmox)."""
        with sessions.begin() as s:
            row = s.get(Integration, "proxmox")
            if row is None or vault is None:
                raise HTTPException(404, "Proxmox isn't connected.")
            cred = vault.decrypt(row.secret, "proxmox")
            try:
                client = proxmox.Client(row.url, cred["token_id"], cred["secret"], cert_pem=row.cert_pem,
                                        transport=proxmox_transport)
                try:
                    row.capabilities = client.check()
                finally:
                    client.close()
                row.error = None
            except proxmox.ProxmoxError as e:
                row.error = str(e)
            row.checked_at = now()
        scanner.trigger()
        status = proxmox_status()
        if status.get("error"):
            raise HTTPException(400, status["error"])
        return status

    api_alerts.add_routes(app, scanner, signed_in, secure, client)
    api_docker.add_routes(app, scanner, signed_in, docker_transport)
    api_health.add_routes(app, scanner, signed_in, monitor)
    api_nas.add_routes(app, scanner, signed_in, vault, nas_reader)
    api_wireguard.add_routes(app, scanner, signed_in, vault, wireguard_transport)

    # ---- integrations: Tailscale -------------------------------------------------------------------
    def tailscale_status() -> dict:
        with sessions.begin() as s:
            v = remotes.view(s, build_graph(s), network_details(s))
            if v is None:
                return {"connected": False}
            return {"connected": True, "remote": len(v["devices"]), "at_home": len(v["at_home"]),
                    "reach": v["reach"], "synced_at": v["synced_at"], "error": v["error"],
                    "expiring": [{"name": n, "days": days} for n, days in remotes.expiring(v)],
                    "to_confirm": [d for d in v["devices"] if d["maybe"]]}

    @app.get("/api/v1/integrations/tailscale", dependencies=signed_in)
    def get_tailscale() -> dict:
        return tailscale_status()

    @app.post("/api/v1/integrations/tailscale", dependencies=signed_in)
    def connect_tailscale(body: TailscaleIn) -> dict:
        if vault is None:
            raise HTTPException(503, "Credential storage isn't available.")
        cred = {"client_id": body.client_id.strip(), "secret": body.secret.strip()}
        try:
            c = tailscale.Client(cred["client_id"], cred["secret"], tailscale_transport)
            try:
                devices = c.devices()
            finally:
                c.close()
        except tailscale.TailscaleError as e:
            raise HTTPException(400, str(e)) from e
        with sessions.begin() as s:
            row = s.get(Integration, "tailscale") or Integration(kind="tailscale", state={})
            row.url, row.secret = tailscale.API, vault.encrypt(cred, "tailscale")
            row.state = {**(row.state or {}), "devices": devices, "synced_at": now().isoformat()}
            row.checked_at, row.error = now(), None
            s.add(row)
        return tailscale_status()

    @app.post("/api/v1/integrations/tailscale/check", dependencies=signed_in)
    def recheck_tailscale() -> dict:
        if vault is None or "tailscale" not in connected():
            raise HTTPException(404, "Tailscale isn't connected.")
        tailscale.sync(scanner.engine, vault, tailscale_transport)
        st = tailscale_status()
        if st.get("error"):
            raise HTTPException(400, st["error"])
        return st

    @app.delete("/api/v1/integrations/tailscale", dependencies=signed_in)
    def disconnect_tailscale() -> dict:
        with sessions.begin() as s:
            row = s.get(Integration, "tailscale")
            if row:
                s.delete(row)
        return {"connected": False}

    @app.post("/api/v1/remote/{node_id}/same", dependencies=signed_in)
    def same_device(node_id: str, body: SameDevice) -> dict:
        """The user says which home device a Tailscale device is, or that it's none of them."""
        with sessions.begin() as s:
            row = s.get(Integration, "tailscale")
            state = (row.state or {}) if row else {}
            if node_id not in {d["id"] for d in state.get("devices", [])}:
                raise HTTPException(404, "No such Tailscale device.")
            ent = s.get(Entity, body.entity_id) if body.entity_id else None
            if body.entity_id and (ent is None or ent.merged_into):
                raise HTTPException(404, "No such device.")
            row.state = {**state, "links": {**state.get("links", {}), node_id: body.entity_id or ""}}
        return tailscale_status()

    # ---- integrations: Cloudflare ------------------------------------------------------------------
    def cloudflare_status() -> dict:
        with sessions.begin() as s:
            v = publics.view(s, build_graph(s), network_details(s))
            return {"connected": False} if v is None else {"connected": True, **v}

    @app.get("/api/v1/integrations/cloudflare", dependencies=signed_in)
    def get_cloudflare() -> dict:
        return cloudflare_status()

    @app.post("/api/v1/integrations/cloudflare", dependencies=signed_in)
    def connect_cloudflare(body: CloudflareIn) -> dict:
        if vault is None:
            raise HTTPException(503, "Credential storage isn't available.")
        token = body.token.strip()
        if not token.isascii() or not token.isprintable() or " " in token:
            raise HTTPException(400, "That doesn't look like a Cloudflare token.")
        account = cloudflare.account_id(body.account)
        if body.account.strip() and account is None:
            raise HTTPException(409, "That isn't an Account ID. It's 32 letters and numbers.")
        try:
            c = cloudflare.Client(token, cloudflare_transport)
            try:
                found = c.inventory(account)
            finally:
                c.close()
        except cloudflare.AccountNeeded as e:
            raise HTTPException(409, str(e)) from e  # the page then asks for it
        except cloudflare.Refused as e:
            raise HTTPException(400, "Cloudflare refused the request. Check the token's permissions.") from e
        except cloudflare.CloudflareError as e:
            raise HTTPException(400, str(e)) from e
        with sessions.begin() as s:
            row = s.get(Integration, "cloudflare") or Integration(kind="cloudflare", state={})
            row.url, row.secret = cloudflare.API, vault.encrypt({"token": token, "account": account}, "cloudflare")
            row.state = {**(row.state or {}), **found, "synced_at": now().isoformat()}
            row.checked_at, row.error = now(), None
            s.add(row)
        return cloudflare_status()

    @app.post("/api/v1/integrations/cloudflare/check", dependencies=signed_in)
    def recheck_cloudflare() -> dict:
        if vault is None or "cloudflare" not in connected():
            raise HTTPException(404, "Cloudflare isn't connected.")
        cloudflare.sync(scanner.engine, vault, cloudflare_transport)
        st = cloudflare_status()
        if st.get("error"):
            raise HTTPException(400, st["error"])
        return st

    @app.delete("/api/v1/integrations/cloudflare", dependencies=signed_in)
    def disconnect_cloudflare() -> dict:
        with sessions.begin() as s:
            row = s.get(Integration, "cloudflare")
            if row:
                s.delete(row)
        return {"connected": False}

    def home_device(s, entity_id: str | None) -> str:  # noqa: ANN001
        ent = s.get(Entity, entity_id) if entity_id else None
        if entity_id and (ent is None or ent.merged_into):
            raise HTTPException(404, "No such device.")
        return entity_id or ""

    @app.post("/api/v1/tunnels/{tunnel_id}/machine", dependencies=signed_in)
    def tunnel_machine(tunnel_id: str, body: TunnelMachine) -> dict:
        """Which home device runs this tunnel (None: somewhere else). One slot per machine it runs on."""
        with sessions.begin() as s:
            row = s.get(Integration, "cloudflare")
            state = (row.state or {}) if row else {}
            tunnel = next((t for t in state.get("tunnels", []) if t["id"] == tunnel_id), None)
            slots = publics.machine_slots(state, tunnel) if tunnel else []
            if body.slot >= len(slots):
                raise HTTPException(404, "Cloudflare doesn't list that.")
            slots[body.slot] = home_device(s, body.entity_id)
            row.state = {**state, "machines": {**state.get("machines", {}), tunnel_id: slots}}
        return cloudflare_status()

    @app.post("/api/v1/doors/{door_id}/target", dependencies=signed_in)
    def door_target(door_id: str, body: SameDevice) -> dict:
        """Which home device a public address leads to (None: not one at home)."""
        with sessions.begin() as s:
            row = s.get(Integration, "cloudflare")
            state = (row.state or {}) if row else {}
            if door_id not in {d["id"] for t in state.get("tunnels", []) for d in t["doors"]}:
                raise HTTPException(404, "Cloudflare doesn't list that.")
            row.state = {**state, "leads_to": {**state.get("leads_to", {}), door_id: home_device(s, body.entity_id)}}
        return cloudflare_status()

    @app.delete("/api/v1/integrations/proxmox", dependencies=signed_in)
    def disconnect_proxmox() -> dict:
        with sessions.begin() as s:
            row = s.get(Integration, "proxmox")
            if row:
                s.delete(row)
        return {"connected": False}

    @app.delete("/api/v1/integrations/opnsense", dependencies=signed_in)
    def disconnect_opnsense() -> dict:
        with sessions.begin() as s:
            row = s.get(Integration, "opnsense")
            if row:
                s.delete(row)
        return {"connected": False}

    @app.get("/api/v1/status", dependencies=signed_in)
    def get_status() -> dict:
        return scan_status()

    @app.get("/api/v1/graph", dependencies=signed_in)
    def get_graph() -> dict:
        with sessions.begin() as s:
            return build_graph(s)

    @app.get("/api/v1/devices/{entity_id}", dependencies=signed_in)
    def device(entity_id: str) -> dict:
        with sessions() as s:
            ent = s.get(Entity, entity_id)
            if ent is None or ent.merged_into:
                raise HTTPException(404, "No such device.")
            idents = s.scalars(select(IdentifierRow).where(IdentifierRow.entity_id == entity_id,
                                                           IdentifierRow.active.is_(True))).all()
            facts = s.scalars(select(Fact).where(Fact.entity_id == entity_id, Fact.open.is_(True))).all()
            p = presence(s, entity_id)
            seen = [f for f in facts if f.kind == "host_seen"]
            return {
                "id": ent.id, "name": display_name(s, ent.id, ent.label), "type": ent.type,
                "category": ent.category, "category_reason": ent.category_reason,
                "confidence": ent.category_confidence, "presence": p.state,
                "first_seen": min((f.first_seen for f in seen), default=None),
                "last_seen": max((f.last_seen for f in seen), default=None),
                "addresses": sorted(i.value for i in idents if i.type in ("ipv4", "ipv6")),
                "macs": sorted(i.value for i in idents if i.type == "mac"),
                "names": sorted({i.value for i in idents if i.type == "hostname"}),
                "ports": sorted(int(f.value["port"]) for f in facts if f.kind == "port_open"
                                and str(f.value.get("port", "")).isdigit()),
                "services": sorted({str(f.value.get("type")) for f in facts if f.kind == "mdns_service"}),
                "sources": sorted({src for f in facts for src in (f.sources or [])}),
                "product": (found := product(s, ent.id)) and found[0],
                "maker": (vendors_of(s, ent.id) or [None])[0],
                "label": ent.label, "user_category": ent.user_category,
                "web": web_links(s, ent.id),
                "hardware": hardware(s, ent.id),
                "design": device_design(s, ent.id),
                "host": next((n.get("host") for n in build_graph(s)["nodes"] if n["id"] == ent.id), None),
                "guests": hosted_guests(s, ent.id),
            }

    @app.patch("/api/v1/devices/{entity_id}", dependencies=signed_in)
    def name_device(entity_id: str, body: DeviceIn) -> dict:
        """The user says what a device is (and/or names it). Scavenger remembers what it looked like, so
        similar devices are recognised too (local only)."""
        from .model.observations import clean_text
        from .model.store import LearnedSignature
        if body.category is not None and body.category not in CATEGORIES:
            raise HTTPException(422, "Unknown device type.")
        with sessions.begin() as s:
            ent = s.get(Entity, entity_id)
            if ent is None or ent.merged_into:
                raise HTTPException(404, "No such device.")
            if body.name is not None:
                ent.label = clean_text(body.name, 80) or None
            if body.category is not None:
                ent.user_category = None if body.category == "unknown" else body.category
                key = learn_key(s, entity_id)
                if key and ent.user_category:
                    row = s.get(LearnedSignature, key) or LearnedSignature(key=key)
                    row.category, row.example = ent.user_category, display_name(s, entity_id, ent.label)
                    s.add(row)
            s.flush()
            apply_classification(s, entity_id)
        return device(entity_id)

    @app.get("/api/v1/runs", dependencies=signed_in)
    def get_runs() -> list[dict]:
        with sessions() as s:
            runs = s.scalars(select(Run).order_by(Run.started_at.desc()).limit(20)).all()
            return [{"id": r.id, "started_at": r.started_at, "finished_at": r.finished_at,
                     "coverage": [{"scope": c.scope, "method": c.method, "status": c.status}
                                  for c in s.scalars(select(Coverage).where(Coverage.run_id == r.id)).all()]}
                    for r in runs]

    @app.post("/api/v1/scans", status_code=status.HTTP_202_ACCEPTED, dependencies=signed_in)
    def start_scan() -> dict:
        if scanner.status.running:
            return {"started": False, "reason": "A scan is already running."}
        scanner.trigger()
        return {"started": True}

    # ---- the web app ----------------------------------------------------------------------------------
    if (web_dir / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=web_dir / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404)
            candidate = (web_dir / path).resolve()
            if path and candidate.is_file() and web_dir.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(web_dir / "index.html")

    return app
