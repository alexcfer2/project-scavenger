"""Identity resolution (docs/MODEL.md §2).

Stable internal IDs; external identifiers are scoped evidence with a strength. An IP address alone never
creates identity; locally administered (randomised) MACs are only medium evidence; weak evidence never
merges entities automatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from .observations import Identifier, IdType, Kind, Observation
from .store import Ambiguity, Decision, Entity, Fact, IdentifierRow, Relationship


class Strength(IntEnum):
    WEAK = 1
    MEDIUM = 2
    STRONG = 3
    AUTHORITATIVE = 4


AUTHORITATIVE_TYPES = {IdType.SERIAL, IdType.PROXMOX_VMID, IdType.CONTAINER_ID, IdType.INTEGRATION_ID}
MEDIUM_TYPES = {IdType.HOSTNAME, IdType.DHCP_CLIENT_ID, IdType.MDNS_INSTANCE}
WEAK_TYPES = {IdType.IPV4, IdType.IPV6}
# Identifiers that belong to one entity at a time: when another entity shows up with it, the old one loses it.
EXCLUSIVE_TYPES = {IdType.IPV4, IdType.IPV6, IdType.MAC, IdType.DHCP_CLIENT_ID}


def is_locally_administered(mac: str) -> bool:
    return bool(int(mac[:2], 16) & 0x02)


def strength_of(ident: Identifier) -> Strength:
    if ident.type in AUTHORITATIVE_TYPES:
        return Strength.AUTHORITATIVE
    if ident.type is IdType.MAC:
        return Strength.MEDIUM if is_locally_administered(ident.value) else Strength.STRONG
    if ident.type in MEDIUM_TYPES:
        return Strength.MEDIUM
    return Strength.WEAK


def entity_type_for(obs: Observation) -> str:
    types = {i.type for i in obs.subject}
    if IdType.PROXMOX_VMID in types or obs.kind is Kind.GUEST:
        return "guest"
    if IdType.CONTAINER_ID in types or obs.kind is Kind.CONTAINER:
        return "container"
    return "device"


@dataclass
class Resolution:
    entity_id: str | None
    created: bool = False
    merged: list[str] = field(default_factory=list)
    ambiguous: bool = False


def _canonical(session: Session, entity_id: str) -> str:
    seen = set()
    while True:
        ent = session.get(Entity, entity_id)
        if ent is None or ent.merged_into is None or entity_id in seen:
            return entity_id
        seen.add(entity_id)
        entity_id = ent.merged_into


def _lookup(session: Session, ident: Identifier) -> set[str]:
    rows = session.scalars(
        select(IdentifierRow.entity_id).where(
            IdentifierRow.type == ident.type.value,
            IdentifierRow.value == ident.value,
            IdentifierRow.scope == ident.scope,
            IdentifierRow.active.is_(True),
        )
    ).all()
    return {_canonical(session, r) for r in rows}


def _has_active(session: Session, entity_id: str, strength: Strength) -> bool:
    rows = session.scalars(
        select(IdentifierRow).where(IdentifierRow.entity_id == entity_id, IdentifierRow.active.is_(True))
    ).all()
    return any(r.strength == strength.name.lower() for r in rows)


def merge(session: Session, target: str, other: str, by: str, reason: str) -> None:
    """Merge `other` into `target`: identifiers, facts and relationships move; recorded and reversible."""
    if target == other:
        return
    for model, cols in ((IdentifierRow, ("entity_id",)), (Fact, ("entity_id",)), (Relationship, ("src", "dst"))):
        for col in cols:
            for row in session.scalars(select(model).where(getattr(model, col) == other)).all():
                setattr(row, col, target)
    ent = session.get(Entity, other)
    ent.merged_into = target
    tgt = session.get(Entity, target)
    tgt.provisional = tgt.provisional and ent.provisional
    session.add(Decision(kind="merge", entities=[target, other], by=by, reason=reason))


def resolve(session: Session, obs: Observation) -> Resolution:
    by_strength: dict[Strength, list[Identifier]] = {s: [] for s in Strength}
    for ident in obs.subject:
        by_strength[strength_of(ident)].append(ident)

    def candidates(strength: Strength) -> set[str]:
        found: set[str] = set()
        for ident in by_strength[strength]:
            found |= _lookup(session, ident)
        return found

    auth, strong, medium, weak = (candidates(s) for s in reversed(Strength))
    etype = entity_type_for(obs)

    def ambiguous(cands: set[str]) -> Resolution:
        session.add(Ambiguity(observation=obs.model_dump(mode="json"), candidates=sorted(cands)))
        return Resolution(None, ambiguous=True)

    def create(provisional: bool) -> Resolution:
        ent = Entity(type=etype, provisional=provisional)
        session.add(ent)
        session.flush()
        return Resolution(ent.id, created=True)

    # 1. Authoritative evidence (VMID, serial, integration id).
    if by_strength[Strength.AUTHORITATIVE]:
        if len(auth) > 1:
            return ambiguous(auth)
        others = strong | medium if auth else strong
        if auth:
            target = next(iter(auth))
            res = Resolution(target)
        elif not strong and len(weak) == 1 and not _has_active(session, next(iter(weak)), Strength.AUTHORITATIVE):
            target = next(iter(weak))  # an authoritative source states this is its own address
            res = Resolution(target)
        elif not strong:
            res = create(provisional=False)
            target = res.entity_id
        else:
            target = sorted(strong)[0]
            res = Resolution(target)
        # Something that already has its own authoritative id (another VMID, serial) is a different thing:
        # never merge it automatically, and never give it a second authoritative id.
        conflicting = {o for o in others - {target} if _has_active(session, o, Strength.AUTHORITATIVE)}
        if not auth and not res.created and _has_active(session, target, Strength.AUTHORITATIVE):
            conflicting.add(target)
        if conflicting:
            return ambiguous({target} | conflicting)
        for other in sorted(others - {target}):
            if other in strong or not _has_active(session, other, Strength.STRONG):
                merge(session, target, other, "rule:authoritative-subject",
                      f"{obs.collector} reports these identifiers as one {etype}")
                res.merged.append(other)
        ent = session.get(Entity, target)
        ent.provisional = False
        if etype != "device":  # e.g. found by ARP first, now known to be a VM
            ent.type = etype
        return res

    # 2. Strong evidence (globally administered MAC).
    if strong:
        return Resolution(next(iter(strong))) if len(strong) == 1 else ambiguous(strong)

    # 3. Medium evidence (hostname, DHCP client id, mDNS name, randomised MAC).
    if medium:
        if len(medium) > 1:
            return ambiguous(medium)
        cand = next(iter(medium))
        # A new real MAC claiming a known name is a different device with the same name (e.g. two
        # "raspberrypi"s), not the same one: don't merge on a name.
        if by_strength[Strength.STRONG] and _has_active(session, cand, Strength.STRONG):
            return create(provisional=True)
        return Resolution(cand)

    # 4. Only new strong/medium identifiers. If the address belongs to a provisional entity known only by its
    #    address (e.g. heard on mDNS before the ARP sweep saw it), this is that entity becoming firm. Otherwise
    #    (the address's holder has its own MAC or name: DHCP gave the address to someone new) a new entity.
    if by_strength[Strength.STRONG] or by_strength[Strength.MEDIUM]:
        if len(weak) == 1:
            cand = next(iter(weak))
            if session.get(Entity, cand).provisional and not _has_active(session, cand, Strength.STRONG) \
                    and not _has_active(session, cand, Strength.MEDIUM):
                return Resolution(cand)
        return create(provisional=True)

    # 5. Only weak (IP): attach to the entity currently holding the address, else a provisional entity.
    if len(weak) == 1:
        return Resolution(next(iter(weak)))
    if len(weak) > 1:
        return ambiguous(weak)
    return create(provisional=True)
