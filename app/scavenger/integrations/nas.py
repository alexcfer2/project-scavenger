"""A NAS, read-only, over SNMP version 3: model, storage health, and network ports with their speeds.

SNMP v3 because it's the one way into a Synology that can't change anything: its web login needs an administrator.
Only v3 with both passwords (SHA and AES), so nothing crosses the network readable; older versions aren't offered.
The standard parts work on other makers' NAS too. Serial numbers are never asked for.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..model.engine import Engine
from ..model.identity import _canonical
from ..model.observations import clean_text
from ..model.store import Integration, now
from ..vault import Vault
from .docker import address

log = logging.getLogger("scavenger.nas")
PORT = 161
MAX_VALUES = 4000

SYS, IF, IFX, IP = "1.3.6.1.2.1.1", "1.3.6.1.2.1.2.2.1", "1.3.6.1.2.1.31.1.1.1", "1.3.6.1.2.1.4.20.1"
STORE, SYN = "1.3.6.1.2.1.25.2.3.1", "1.3.6.1.4.1.6574"
WALKS = [f"{SYS}.1", f"{SYS}.5", f"{IF}.3", f"{IF}.6", f"{IF}.8", f"{IFX}.1", f"{IFX}.15", f"{IP}.2",
         f"{STORE}.3", f"{STORE}.4", f"{STORE}.5", f"{STORE}.6",
         f"{SYN}.1.1", f"{SYN}.1.2", f"{SYN}.1.5.1", f"{SYN}.1.5.3", f"{SYN}.1.5.4",
         f"{SYN}.2.1.1.2", f"{SYN}.2.1.1.3", f"{SYN}.2.1.1.5", f"{SYN}.2.1.1.6", f"{SYN}.3.1.1.2", f"{SYN}.3.1.1.3"]
RAID = {1: "ok", 7: "ok", 8: "ok", 11: "degraded", 12: "crashed"}  # anything else: busy (repairing, expanding…)
Values = dict[str, int | bytes]
Reader = Callable[[str, int, dict], Values]


class NasError(RuntimeError):
    pass


def new_kind() -> str:
    return f"nas:{secrets.token_hex(6)}"


def read(ip: str, port: int, cred: dict) -> Values:
    return asyncio.run(asyncio.wait_for(_read(ip, port, cred), 90))


async def _read(ip: str, port: int, cred: dict) -> Values:
    from pysnmp.hlapi.v3arch import asyncio as snmp
    engine = snmp.SnmpEngine()
    out: Values = {}
    try:
        user = snmp.UsmUserData(cred["user"], cred["auth"], cred["privacy"],
                                authProtocol=snmp.usmHMACSHAAuthProtocol, privProtocol=snmp.usmAesCfb128Protocol)
        target = await snmp.UdpTransportTarget.create((ip, port), timeout=3, retries=1)
        for base in WALKS:
            async for problem, status, _, found in snmp.bulk_walk_cmd(
                    engine, user, target, snmp.ContextData(), 0, 25, snmp.ObjectType(snmp.ObjectIdentity(base)),
                    lookupMib=False, lexicographicMode=False):
                if problem:
                    raise NasError(explain(str(problem)))
                if status:
                    break  # this part isn't offered
                for oid, value in found:
                    v = number_or_bytes(value)
                    if v is not None:
                        out[str(oid)] = v
                if len(out) > MAX_VALUES:
                    raise NasError("It sent far more than Scavenger expected.")
    finally:
        engine.close_dispatcher()
    return out


def number_or_bytes(value: object) -> int | bytes | None:
    if hasattr(value, "asOctets"):
        raw = value.asOctets()
        return bytes(raw[:500])
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None


def explain(problem: str) -> str:
    p = problem.lower()
    if "timeout" in p or "no snmp response" in p:
        return ("It didn't answer. Check that SNMPv3 is switched on there, and that its firewall lets Scavenger "
                "through (UDP port 161). A wrong privacy password also looks like this.")
    if "user" in p:
        return "It doesn't know that user name. Check the SNMPv3 user name."
    if "digest" in p or "auth" in p:
        return "It didn't accept the password. Check the first password, and that its protocol is SHA."
    if "decrypt" in p or "priv" in p or "cipher" in p:
        return "It didn't accept the privacy password. Check the second password, and that its protocol is AES."
    return "It answered in a way Scavenger doesn't understand."


# ---- making sense of it

def column(v: Values, base: str) -> dict[str, int | bytes]:
    return {k[len(base) + 1:]: x for k, x in v.items() if k.startswith(base + ".")}


def text(x: object, limit: int = 80) -> str:
    return clean_text(x.decode("utf-8", "replace"), limit) if isinstance(x, bytes) else ""


def num(x: object) -> int | None:
    return x if isinstance(x, int) else None


PHYSICAL = re.compile(r"^(eth|en[opsx]|em|igb|igc|ix|ixl|re|bge|mlx|lan|sfp)\w*\d\w*$", re.I)


def ports(v: Values) -> list[dict]:
    """The sockets on the back: Ethernet, with a hardware address, not a bridge, bond or virtual interface."""
    kinds, macs, state = column(v, f"{IF}.3"), column(v, f"{IF}.6"), column(v, f"{IF}.8")
    speeds, addresses = column(v, f"{IFX}.15"), column(v, f"{IP}.2")
    out = []
    for i, raw in column(v, f"{IFX}.1").items():
        name = text(raw, 20)
        mac = macs.get(i, b"")
        if kinds.get(i) != 6 or not PHYSICAL.match(name) or not isinstance(mac, bytes) or not any(mac):
            continue
        up = state.get(i) == 1
        mbit = num(speeds.get(i))
        # An address may sit on the port itself or on a same-named layer above it (Synology's ovs_eth0).
        mine = {j for j, x in column(v, f"{IFX}.1").items() if j == i or text(x, 20) == f"ovs_{name}"}
        out.append({"nic": name, "used": up, "speed_mbit": mbit if up and mbit and mbit < 800000 else None,
                    "addresses": sorted(a for a, j in addresses.items() if str(j) in mine)})
    return sorted(out, key=lambda p: p["nic"])[:16]


def volumes(v: Values) -> list[dict]:
    unit, size, used = (column(v, f"{STORE}.{n}") for n in (4, 5, 6))
    out = []
    for i, raw in column(v, f"{STORE}.3").items():
        name = text(raw)
        u, total, taken = num(unit.get(i)), num(size.get(i)), num(used.get(i))
        if re.match(r"^/(volume\w+|mnt/\w+|share/\w+)$", name) and u and total and taken is not None:
            total, taken = total % 2**32, taken % 2**32  # big disks arrive as negative numbers
            out.append({"name": name.lstrip("/"), "total_gb": round(u * total / 1e9),
                        "used": round(100 * taken / total)})
    return sorted((x for x in out if 0 <= x["used"] <= 100), key=lambda x: x["name"])[:32]


def report(v: Values) -> dict:
    if not v:
        raise NasError("It answered, but shared nothing.")
    disks = []
    model, health, heat = (column(v, f"{SYN}.2.1.1.{n}") for n in (3, 5, 6))
    for i, raw in column(v, f"{SYN}.2.1.1.2").items():
        disks.append({"name": text(raw, 40), "model": text(model.get(i), 40),
                      "state": "failing" if health.get(i) in (4, 5) else "ok", "temperature": num(heat.get(i))})
    states = column(v, f"{SYN}.3.1.1.3")
    pools = [{"name": text(raw, 40), "state": RAID.get(states.get(i), "busy")}
             for i, raw in column(v, f"{SYN}.3.1.1.2").items()]
    name = text(v.get(f"{SYN}.1.5.1.0"), 40)
    return {"model": f"Synology {name}" if name else None, "name": text(v.get(f"{SYS}.5.0"), 60),
            "version": text(v.get(f"{SYN}.1.5.3.0"), 40) or None, "update": v.get(f"{SYN}.1.5.4.0") == 1,
            "temperature": num(v.get(f"{SYN}.1.2.0")), "failed": v.get(f"{SYN}.1.1.0") == 2,
            "ports": ports(v), "volumes": volumes(v), "disks": disks[:64], "pools": pools[:32]}


def rows(s: Session) -> list[Integration]:
    return list(s.scalars(select(Integration).where(Integration.kind.like("nas:%")).order_by(Integration.kind)))


def sync(engine: Engine, vault: Vault, reader: Reader = read) -> None:
    with engine.sessions() as s:
        todo = [(r.kind, address(s, _canonical(s, r.state["entity"])), r.secret) for r in rows(s)]
    for kind, ip, secret in todo:
        found, error = None, None
        try:
            if ip is None:
                raise NasError("Scavenger doesn't know its address right now.")
            found = report(call(reader, ip, vault.decrypt(secret, kind)))
        except (NasError, ValueError, KeyError) as e:
            error = str(e) if isinstance(e, NasError) else "The saved passwords can't be read. Connect it again."
            log.warning("nas sync failed: %s", error)
        with engine.sessions.begin() as s:
            row = s.get(Integration, kind)
            if row is None:
                continue
            row.error = error
            if found:
                row.state, row.checked_at = {**row.state, "report": found}, now()


def call(reader: Reader, ip: str, cred: dict) -> Values:
    """Whatever goes wrong in the SNMP library is a NasError here, and never repeats a password."""
    try:
        return reader(ip, PORT, cred)
    except NasError:
        raise
    except TimeoutError:
        raise NasError(explain("timeout")) from None
    except Exception as e:  # noqa: BLE001  the library raises many kinds
        log.warning("snmp: %s", type(e).__name__)
        raise NasError(explain("")) from None
