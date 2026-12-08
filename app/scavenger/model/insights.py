"""Insights and next steps: what the first screen shows (CONCEPT.md §2, MODEL.md §6).

Insights use only what discovery already observed (no probing for weaknesses: THREAT-MODEL.md §4.4).
Each one is plain language, says why it matters, and lists the devices it is about.
"""

from __future__ import annotations

import hashlib
import ipaddress
from dataclasses import asdict, dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from .store import Coverage, Fact, Integration, Run, Setting

LEVELS = {"action": 3, "worth_a_look": 2, "info": 1}
SMART = {"camera", "iot_other", "smart_plug_switch", "sensor_hub", "tv_media", "speaker_assistant"}
INFRA = {"server", "nas", "hypervisor", "computer"}
ADMIN = {"router", "nas", "hypervisor", "firewall", "switch", "access_point", "printer"}
HTTPS_PORTS = {443, 8443, 5001, 9443}
LEGACY = {23: "Telnet", 21: "FTP"}


@dataclass
class Insight:
    rule: str
    level: str
    title: str
    explanation: str
    entities: list[str] = field(default_factory=list)
    next_step: str | None = None
    dismiss: str | None = None  # set: can be hidden until what it's about (this) changes


@dataclass
class NextStep:
    id: str
    title: str
    value: str
    minutes: int
    available: bool = False  # the action itself arrives in a later milestone


HIDDEN = "hidden-insights"


def about(*things: str) -> str:
    return hashlib.sha256("|".join(sorted(things)).encode()).hexdigest()[:16]


def dismissed(s: Session) -> dict[str, str]:
    row = s.get(Setting, HIDDEN)
    return dict(row.value) if row else {}


def dismiss(s: Session, rule: str | None, state: str | None) -> None:
    """Hide one suggestion, until what it's about changes. No rule: show them all again."""
    row = s.get(Setting, HIDDEN)
    if row is None:
        row = Setting(key=HIDDEN, value={})
        s.add(row)
    row.value = dict(list({**row.value, rule: state}.items())[-100:]) if rule else {}


def _ports(s: Session) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for f in s.scalars(select(Fact).where(Fact.kind == "port_open", Fact.open.is_(True))).all():
        if str(f.value.get("port", "")).isdigit():
            out.setdefault(f.entity_id, set()).add(int(f.value["port"]))
    return out


def _segments(s: Session) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for f in s.scalars(select(Fact).where(Fact.kind == "host_seen", Fact.open.is_(True))).all():
        out.setdefault(f.entity_id, set()).add(f.scope)
    return out


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def router_state(s: Session) -> dict:
    row = s.get(Integration, "opnsense")
    return (row.state or {}) if row else {}


def network_details(s: Session) -> list[dict]:
    """Every network Scavenger knows: swept itself and/or reported by the router, with the router's names."""
    local = sorted({c.scope for c in s.scalars(select(Coverage).where(Coverage.method == "arp-sweep",
                                                                    Coverage.status == "ok")).all()})
    out = {sc: {"scope": sc, "subnet": sc.rsplit(":", 1)[-1], "name": None, "vlan": None, "local": True}
           for sc in local}
    for n in router_state(s).get("networks", []):
        entry = out.setdefault(n["scope"], {"scope": n["scope"], "subnet": n["subnet"], "local": False})
        entry.update(name=n.get("name"), vlan=n.get("vlan"), nic=n.get("interface"), speed_mbit=n.get("speed_mbit"))
    return sorted(out.values(), key=lambda n: (not n["local"], n["subnet"]))


def network_ports(s: Session, graph: dict) -> dict[str, list[dict]]:
    """The physical network ports Scavenger knows by name: the router's and the Proxmox machines'."""
    out: dict[str, list[dict]] = {}
    details = network_details(s)
    gateway = next((n["id"] for n in graph["nodes"] if n.get("gateway")), None)
    state = router_state(s)
    ports: dict[str, dict] = {}
    if nic := (state.get("wan") or {}).get("interface"):
        ports[nic] = {"nic": nic, "wan": True, "scopes": []}
    for n in details:
        if n.get("nic"):
            ports.setdefault(n["nic"], {"nic": n["nic"], "wan": False, "scopes": []})["scopes"].append(n["scope"])
    if gateway and ports:
        out[gateway] = [p | {"used": True} for p in ports.values()]

    from .storage import view as storage_view
    for eid, box in storage_view(s, graph).items():
        if box.get("ports") and eid not in out:
            out[eid] = [{"nic": p["nic"], "wan": False, "used": p["used"], "speed_mbit": p["speed_mbit"],
                         "scopes": [d["scope"] for d in details
                                    if any(_within(a, d["subnet"]) for a in p["addresses"])]}
                        for p in box["ports"]]

    from ..integrations import hypervisor_sync
    live = {n["id"] for n in graph["nodes"]}
    for eid in live - set(out):
        if not (found := hypervisor_sync.node_of(s, eid)):
            continue
        row, node = found
        if nics := (row.state or {}).get("node_nics", {}).get(node):
            out[eid] = [{"nic": n["nic"], "wan": False, "used": n["used"],
                         "scopes": [d["scope"] for d in details
                                    if any(_within(a, d["subnet"]) for a in n["addresses"])]}
                        for n in nics]
    return out


def _within(address: str, subnet: str) -> bool:
    try:
        return ipaddress.ip_address(address) in ipaddress.ip_network(subnet)
    except ValueError:
        return False


def summarise(s: Session, graph: dict) -> dict:
    nodes = [n for n in graph["nodes"] if n["presence"] in ("present", "stale")]
    unknown = [n for n in nodes if n["category"] == "unknown"]
    details = network_details(s)
    return {"devices": len(nodes), "identified": len(nodes) - len(unknown), "unknown": len(unknown),
            "networks": [n["subnet"] for n in details], "network_details": details,
            "wan": router_state(s).get("wan") or None}


def _public_insights(s: Session, graph: dict) -> list[Insight]:
    from . import public
    v = public.view(s, graph)
    out: list[Insight] = []
    if v is None:
        return out
    up = [d for d in v["doors"] if d["status"] in ("healthy", "degraded")]
    risky = [d for d in up if d["protection"] == "open" and d["target"]
             and d["target"]["category"] in public.SENSITIVE]
    from . import apps
    found = apps.view(s, graph)
    strong = [(d, p) for d in up if d["protection"] == "open" and d not in risky and (p := apps.powerful(s, d, found))]
    control = [(d, name) for d, (kind, name) in strong if kind == "control"]
    if control:
        d, name = control[0]
        out.append(Insight("public-control", "action", f"Anyone on the internet can open {name}",
                           f"{d['label']} leads to it. It can control your machines or data, so keep it private: "
                           "remove the public address, or put it behind a Cloudflare Access login.",
                           sorted({x["target"]["id"] for x, _ in control})))
    vaults = [(d, name) for d, (kind, name) in strong if kind == "passwords"]
    if vaults:
        d, name = vaults[0]
        out.append(Insight("public-passwords", "worth_a_look", "Your password manager is open to the internet",
                           f"Anyone can reach {name}'s login at {d['label']}. Check that new sign-ups and its admin "
                           "page are off, and that everyone uses two-step login. Safest is to remove the public "
                           "address and use it at home or over a VPN. A Cloudflare login isn't the answer here: it "
                           "usually breaks the phone app.", sorted({x["target"]["id"] for x, _ in vaults}),
                           dismiss=about(*(x["label"] for x, _ in vaults))))
    if risky:
        d = risky[0]
        out.append(Insight("public-sensitive", "action", f"Anyone on the internet can open {d['target']['name']}",
                           f"{d['label']} leads straight to it, and Cloudflare doesn't ask for a login first. Devices "
                           "like this are usually kept private, or behind a Cloudflare Access login.",
                           sorted({x["target"]["id"] for x in risky})))
    down = [t for t in v["tunnels"] if t["status"] == "down" and t["doors"]]
    if down:
        out.append(Insight("tunnel-down", "worth_a_look", f"The tunnel {down[0]['name']} is down",
                           f"{_plural(down[0]['doors'], 'public address', 'public addresses')} can't be reached "
                           "until it's back.", [m["id"] for t in down for m in t["machines"]]))
    broken = [d for d in up if d["target"] and d["target"]["presence"] == "absent"]
    if broken:
        out.append(Insight("public-broken", "worth_a_look", f"{broken[0]['label']} leads to a device that's gone",
                           f"It points at {broken[0]['target']['name']}, which no longer answers.",
                           [broken[0]["target"]["id"]]))
    plain = [d for d in up if d["protection"] == "open" and d not in risky
             and d not in [x for x, _ in strong]]
    if plain:
        out.append(Insight("public-open", "worth_a_look",
                           f"{_plural(len(plain), 'address is', 'addresses are')} open to anyone on the internet",
                           ", ".join(d["label"] for d in plain[:4]) + ". Fine for a public website. For anything "
                           "else, a Cloudflare Access login keeps strangers out.",
                           sorted({d["target"]["id"] for d in plain if d["target"]}),
                           dismiss=about(*(d["label"] for d in plain))))
    return out


def _slow_links(state: dict) -> list[Insight]:
    best = state.get("best_mbit") or {}

    def was(n: dict) -> int:
        return best.get(n["interface"], 0)
    slow = [n for n in state.get("networks", []) if n.get("speed_mbit") and n.get("link") == "up"
            and n["speed_mbit"] < max(1000, was(n))]
    slow = [n for n in slow if not n.get("vlan")] or slow  # a VLAN is as slow as the cable it shares
    if not slow:
        return []

    def speed(mbit: int) -> str:
        return f"{mbit / 1000:g} Gbit/s" if mbit >= 1000 else f"{mbit} Mbit/s"
    names = [n["name"] for n in slow]
    if len(slow) == 1:
        title = f"Your router's link to {names[0]} runs at {speed(slow[0]['speed_mbit'])}"
    else:
        title = f"Your router's links to {', '.join(names[:-1])} and {names[-1]} are slow"
    each = ". ".join(f"{n['name']}: {speed(n['speed_mbit'])}"
                     + (f" (was {speed(was(n))})" if was(n) > n["speed_mbit"] else "") for n in slow)
    where = ", port ".join(n["interface"] for n in slow if not n.get("vlan"))
    return [Insight("slow-link", "worth_a_look", title,
                    f"{each}. Usually a worn or loose cable, or a slow port at the other end. Start with the cable "
                    f"at the router itself{f' (port {where})' if where else ''}. The whole network shares it.",
                    [], dismiss=about(*(f"{n['interface']} {n['speed_mbit']}" for n in slow)))]


def insights(s: Session, graph: dict, limit: int = 5) -> list[dict]:
    nodes = {n["id"]: n for n in graph["nodes"] if n["presence"] in ("present", "stale")}
    ports, segs = _ports(s), _segments(s)
    out: list[Insight] = _public_insights(s, graph)  # first: what the whole internet can see matters most

    out += _slow_links(router_state(s))

    from . import health
    tracking = s.get(Setting, "health")
    if tracking and tracking.value.get("ping"):
        h = health.view(s, graph)
        seen = health.notable(h, graph)
        if off := seen["off"]:
            names = ", ".join(n["name"] for n in off[:3])
            out.append(Insight("health-off", "worth_a_look",
                               f"{names} stopped answering" if len(off) < 4
                               else f"{len(off)} devices stopped answering",
                               "Usually on, but not answering pings any more. Check it's switched on and connected.",
                               [n["id"] for n in off], dismiss=about(*(n["id"] for n in off))))
        if bad := seen["bad"]:
            n = bad[0]
            out.append(Insight("health-loss", "worth_a_look",
                               f"{n['name']} has a poor connection" if len(bad) == 1
                               else f"{len(bad)} devices have a poor connection",
                               f"{n['name']} missed {round(h[n['id']]['loss'])}% of pings in the last 6 hours. On "
                               "Wi-Fi that's usually a weak signal; on a cable, try another one.",
                               [n["id"] for n in bad], dismiss=about(*(n["id"] for n in bad))))
    from . import vpn
    if old := vpn.unused(vpn.view(s, graph)):
        out.append(Insight("wireguard-unused", "worth_a_look",
                           f"{_plural(len(old), 'WireGuard device')} not used for 3 months or more",
                           ", ".join(p["name"] for p in old[:4]) + ". Each is a key to your network. Remove the ones "
                           "you no longer need.", [], dismiss=about(*(p["id"] for p in old))))
    from . import storage
    for e, box in storage.view(s, graph).items():
        for n, (level, what, why) in enumerate(storage.problems(box) if e in nodes else []):
            out.append(Insight(f"nas-{e}-{n}", level, f"{nodes[e]['name']} {what}", why, [e]))

    for port, proto in LEGACY.items():
        hits = [e for e in nodes if port in ports.get(e, set())]
        if hits:
            names = ", ".join(nodes[e]["name"] for e in hits[:3])
            out.append(Insight(f"legacy-{proto.lower()}", "action",
                               f"{names} {'accepts' if len(hits) == 1 else 'accept'} {proto}",
                               f"{proto} sends passwords across your network unencrypted. Turn it off if you "
                               "don't need it, or use SSH or SFTP instead.", hits))

    def only_plain_http(e: str) -> bool:
        pages = s.scalars(select(Fact).where(Fact.entity_id == e, Fact.kind == "http_info", Fact.open.is_(True))).all()
        if any(str(f.value.get("url", "")).startswith("https://") for f in pages):
            return False  # it has an HTTPS page
        if any(str(f.value.get("redirect", "")).startswith("https://") for f in pages):
            return False  # port 80 just sends you to HTTPS
        return not (ports.get(e, set()) & HTTPS_PORTS)

    plain = [e for e, n in nodes.items() if n["category"] in ADMIN and 80 in ports.get(e, set()) and only_plain_http(e)]
    if plain:
        first = nodes[plain[0]]["name"]
        title = (f"{first}'s web page is reachable without HTTPS" if len(plain) == 1
                 else f"{_plural(len(plain), 'admin page')} reachable without HTTPS")
        out.append(Insight("admin-without-https", "worth_a_look", title,
                           "Passwords typed there travel unencrypted across your network. Most devices can "
                           "switch HTTPS on in their settings.", plain))

    by_seg: dict[str, set[str]] = {}
    for e in nodes:
        for seg in segs.get(e, ()):
            by_seg.setdefault(seg, set()).add(e)
    mixed: list[str] = []
    others: set[str] = set()
    for members in by_seg.values():
        smart = [e for e in members if nodes[e]["category"] in SMART]
        infra = {nodes[e]["category"] for e in members if nodes[e]["category"] in INFRA}
        if smart and infra:
            mixed += smart
            others |= infra
    if mixed:
        kinds = sorted({nodes[e]["category"] for e in mixed})
        what = "Cameras" if kinds == ["camera"] else "Cameras and smart devices" if "camera" in kinds \
            else "Smart devices"
        whom = "computers" if others == {"computer"} else "servers" if "computer" not in others \
            else "servers and computers"
        out.append(Insight("smart-devices-with-servers", "worth_a_look", f"{what} share a network with your {whom}",
                           "If one of them is compromised, it can reach everything else. Many homelabs give "
                           "them their own network (a VLAN).", sorted(set(mixed)), "design"))

    runs = s.scalars(select(Run).where(Run.finished_at.is_not(None)).order_by(Run.started_at.desc()).limit(2)).all()
    if len(runs) == 2:
        # Only networks Scavenger was already watching: devices on a newly connected network aren't "new".
        watched = {c.scope for c in s.scalars(select(Coverage).where(Coverage.status == "ok",
                                                                     Coverage.run_id == runs[1].id)).all()}
        seen = s.scalars(select(Fact).where(Fact.kind == "host_seen", Fact.open.is_(True))).all()
        new = sorted({f.entity_id for f in seen if f.first_seen >= runs[0].started_at and f.entity_id in nodes
                      and f.scope in watched})
        if new:
            out.append(Insight("new-devices", "worth_a_look", f"{_plural(len(new), 'new device')} since the last scan",
                               "Check you recognise them.", new))

    unknown = [e for e, n in nodes.items() if n["category"] == "unknown"]
    silent = [e for e in unknown if not ports.get(e)]
    if unknown:
        out.append(Insight("unidentified", "info", f"{_plural(len(unknown), 'device')} not identified yet",
                           "They answer on the network but show nothing Scavenger recognises"
                           + (", often because a firewall hides their services." if silent else ".")
                           + " Naming them completes your map.", unknown, "name-devices"))

    summary = summarise(s, graph)
    wan = summary["wan"] or {}
    if wan.get("online") is False:
        out.append(Insight("internet-offline", "action", "Your internet connection is down",
                           "Your router reports its internet gateway as offline.", []))
    from . import remote
    tailnet = remote.view(s, graph, summary["network_details"])
    if soon := remote.expiring(tailnet):
        name, days = soon[0]
        when = "has run out" if days == 0 else f"runs out in {_plural(days, 'day')}"
        out.append(Insight("tailscale-expiry", "worth_a_look", f"{name}'s Tailscale login {when}"
                           + (f" (and {len(soon) - 1} more)" if len(soon) > 1 else ""),
                           "After that it drops off Tailscale until someone signs in on it again. For a machine that "
                           "gives you remote access, you can turn off key expiry in Tailscale.", []))
    for r in (tailnet or {}).get("reach", []):
        out.append(Insight(f"tailscale-reach-{r['name']}", "info",
                           f"Remote devices can reach {' and '.join(r['networks'])} through {r['name']}",
                           "It shares these networks over Tailscale, so devices on your Tailscale can be routed to "
                           "them unless your Tailscale access rules say otherwise.", []))
    if wan.get("cgnat"):
        out.append(Insight("cgnat", "info", "Your internet address is shared (CGNAT)",
                           f"Your provider gives your router {wan.get('address')}, an address shared with other "
                           "customers, so opening a port on the router won't let anyone in over IPv4. Remote access "
                           "needs a tunnel or VPN. It isn't a shield, though: a tunnel gets around it, and so can "
                           "IPv6.", []))
    if len(summary["networks"]) == 1:
        out.append(Insight("one-network", "info", f"Scavenger sees one network ({summary['networks'][0]})",
                           "If your router has more networks (VLANs) for Wi-Fi, guests or smart devices, "
                           "connecting it lets Scavenger see those too.", [], "connect-router"))

    hidden = dismissed(s)
    out = [i for i in out if not i.dismiss or hidden.get(i.rule) != i.dismiss]
    out.sort(key=lambda i: -LEVELS[i.level])
    return [asdict(i) for i in out[:limit]]


def next_steps(graph: dict, connected: set[str] = frozenset(), uses_tailscale: bool = False,
               uses_wireguard: bool = False) -> list[dict]:
    nodes = [n for n in graph["nodes"] if n["presence"] in ("present", "stale")]
    unknown = sum(1 for n in nodes if n["category"] == "unknown")
    steps = []
    if unknown:
        steps.append(NextStep("name-devices", f"Name {_plural(unknown, 'unknown device')}",
                              "Get a complete inventory", 2, available=True))
    if "opnsense" not in connected:
        steps.append(NextStep("connect-router", "Connect your router",
                              "See every network and device, not just this one", 2, available=True))
    if any(n["category"] == "hypervisor" for n in nodes) and not any(k.split(":")[0] == "proxmox" for k in connected):
        steps.append(NextStep("connect-proxmox", "Connect Proxmox", "See which VMs and containers run where", 1,
                              available=True))
    if uses_tailscale and "tailscale" not in connected:
        steps.append(NextStep("connect-tailscale", "Connect Tailscale", "See the devices that reach you from afar", 2,
                              available=True))
    if uses_wireguard and not any(k.startswith("wg:") for k in connected):
        steps.append(NextStep("connect-wireguard", "Connect WireGuard", "See who has a key to your network", 2,
                              available=True))
    steps.append(NextStep("design", "Design how you want it", "Scavenger will tell you when reality drifts", 5))
    return [asdict(x) for x in steps]
