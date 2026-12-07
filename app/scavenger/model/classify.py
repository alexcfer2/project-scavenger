"""Device classification (docs/MODEL.md §3): user label > integration > signature > heuristic.

M1 has the heuristic layer only: ports and mDNS service types. Local learning from labels and the
community catalogue come later; both reuse `signature()`.
"""

from __future__ import annotations

import html
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .store import Entity, Fact


@dataclass(frozen=True)
class Rule:
    category: str
    confidence: float
    reason: str
    ports: frozenset[int] = frozenset()  # all must be open
    any_ports: frozenset[int] = frozenset()  # at least one must be open
    mdns: frozenset[str] = frozenset()  # any must be advertised
    without: frozenset[int] = frozenset()  # none of these may be open
    only: bool = False  # `ports` must be exactly the open ports
    role: str = ""  # a role fact, e.g. "gateway"


WEB = frozenset({80, 443, 3000, 8080, 8443, 9000})

# First match wins: specific before generic.
RULES = [
    Rule("server", 1.0, "this is the machine Scavenger runs on", role="self"),
    Rule("router", 0.95, "your network's gateway", role="gateway"),
    Rule("hypervisor", 0.9, "Proxmox web interface (port 8006)", ports=frozenset({8006})),
    Rule("nas", 0.8, "file sharing and a NAS web interface (ports 445, 5000)", ports=frozenset({445}),
         any_ports=frozenset({5000, 5001})),
    Rule("printer", 0.85, "advertises printing",
         mdns=frozenset({"_ipp._tcp", "_printer._tcp", "_pdl-datastream._tcp"})),
    Rule("tv_media", 0.8, "advertises casting", mdns=frozenset({"_googlecast._tcp", "_airplay._tcp", "_raop._tcp"})),
    Rule("server", 0.8, "Home Assistant", mdns=frozenset({"_home-assistant._tcp"})),
    Rule("server", 0.75, "Home Assistant web interface (port 8123)", ports=frozenset({8123})),
    Rule("camera", 0.75, "video streaming (RTSP, port 554)", ports=frozenset({554}), without=frozenset({22, 445})),
    Rule("server", 0.7, "DNS server (port 53)", ports=frozenset({53})),
    Rule("iot_other", 0.5, "speaks MQTT only (port 1883)", ports=frozenset({1883}), only=True),
    Rule("server", 0.6, "MQTT broker (port 1883)", ports=frozenset({1883})),
    Rule("server", 0.5, "runs web services", ports=frozenset({22}), any_ports=WEB),
    Rule("server", 0.4, "Linux or Unix machine reachable by SSH", ports=frozenset({22})),
    Rule("server", 0.35, "runs web services", any_ports=WEB),
]


# Homelab hostnames are often telling ("pve1", "truenas", "pihole"). Used only when ports say little.
NAME_HINTS = [
    (r"(^|[-_.])(pve|proxmox)", "hypervisor", "its name suggests Proxmox"),
    (r"truenas|synology|unraid|(^|[-_.])nas([-_.\d]|$)|diskstation", "nas", "its name suggests a NAS"),
    (r"opnsense|pfsense|router|gateway|mikrotik|unifi-?gw|udm", "router", "its name suggests a router"),
    (r"pihole|pi-hole|adguard", "server", "its name suggests a DNS server"),
    (r"(^|[-_.])(cam|camera|ipcam|doorbell)", "camera", "its name suggests a camera"),
    (r"printer|laserjet|officejet|epson|brother", "printer", "its name suggests a printer"),
    (r"iphone|android|pixel|galaxy|(^|[-_.])watch([-_.\d]|$)", "phone", "its name suggests a phone or watch"),
    (r"homepod|echo-?dot|alexa|google-?home|nest-?(mini|hub|audio)|sonos", "speaker_assistant",
     "its name suggests a smart speaker"),
    (r"macbook|imac|mac-?mini|surface|laptop|desktop|thinkpad|(^|[-_.])pc([-_.\d]|$)", "computer",
     "its name suggests a computer"),
    (r"espressif|esp32|esp8266|(^|[-_.])esp[-_]|tasmota|shelly|sonoff|zigbee|wled|tuya", "iot_other",
     "its name suggests a smart-home device"),
    (r"cubo|nanit|owlet|babycam|baby-?monitor", "camera", "its name suggests a baby monitor camera"),
    (r"ipad|tablet", "tablet", "its name suggests a tablet"),
    (r"chromecast|appletv|apple-tv|roku|(^|[-_.])tv([-_.\d]|$)", "tv_media", "its name suggests a TV or media player"),
]


def names_of(s: Session, entity_id: str) -> list[str]:
    from .store import IdentifierRow
    names = [r.value for r in s.scalars(select(IdentifierRow).where(
        IdentifierRow.entity_id == entity_id, IdentifierRow.type == "hostname", IdentifierRow.active.is_(True))).all()]
    names += [str(f.value.get("name", "")) for f in s.scalars(select(Fact).where(
        Fact.entity_id == entity_id, Fact.kind == "name", Fact.open.is_(True))).all()]
    return [n.lower() for n in names if n]


# The network card's manufacturer (from the router's ARP table). Only used when ports say little.
VENDOR_HINTS = [
    (r"espressif|tuya|shelly|allterco|sonoff|itead|lifx", "iot_other", "its maker builds smart-home devices"),
    (r"hikvision|dahua|reolink|amcrest|axis comm|uniview|ezviz|wyze", "camera", "its maker builds cameras"),
    (r"ubiquiti|tp-link corporation|ruckus|aruba|eero", "access_point", "its maker builds network equipment"),
    (r"sonos|bose|harman", "speaker_assistant", "its maker builds speakers"),
    (r"amazon|google|nest labs", "speaker_assistant", "its maker builds smart speakers and displays"),
    (r"synology|qnap|western digital", "nas", "its maker builds NAS devices"),
    (r"brother|seiko epson|canon|hewlett|xerox|kyocera|lexmark", "printer", "its maker builds printers"),
    (r"raspberry", "server", "a Raspberry Pi"),
    (r"philips lighting|signify|ikea of sweden|lutron|ecobee|netatmo", "sensor_hub",
     "its maker builds smart-home hubs"),
    (r"roku|nvidia|sony interactive|nintendo|microsoft xbox|valve", "tv_media", "its maker builds media devices"),
    (r"d&m holdings|denon|marantz|yamaha|onkyo|pioneer|harman kardon", "tv_media",
     "its maker builds AV receivers and audio"),
    (r"sungrow|fronius|sma solar|solaredge|enphase|goodwe|growatt", "iot_other", "its maker builds solar inverters"),
    (r"ai-link|gaoshengda|beken|realtek semiconductor|hui zhou", "iot_other",
     "its network chip is common in smart devices"),
    (r"tesla", "iot_other", "a Tesla device"),
]


def vendors_of(s: Session, entity_id: str) -> list[str]:
    q = select(Fact).where(Fact.entity_id == entity_id, Fact.kind == "interface", Fact.open.is_(True))
    return [str(f.value.get("vendor", "")).lower() for f in s.scalars(q).all() if f.value.get("vendor")]


def from_vendor(s: Session, entity_id: str) -> tuple[str, float, str] | None:
    import re
    for vendor in vendors_of(s, entity_id):
        for pattern, category, reason in VENDOR_HINTS:
            if re.search(pattern, vendor):
                return category, 0.45, reason
    return None


def from_name(s: Session, entity_id: str) -> tuple[str, float, str] | None:
    import re
    for name in names_of(s, entity_id):
        for pattern, category, reason in NAME_HINTS:
            if re.search(pattern, name):
                return category, 0.5, reason
    return None


# What a device's own web page calls itself. Strongest evidence after the user's word and integrations.
PRODUCTS = [
    (r"opnsense", "OPNsense", "router"),
    (r"pfsense", "pfSense", "router"),
    (r"mikrotik|routeros", "MikroTik", "router"),
    (r"proxmox virtual environment|proxmox ve", "Proxmox VE", "hypervisor"),
    (r"proxmox backup server", "Proxmox Backup Server", "server"),
    (r"home assistant", "Home Assistant", "server"),
    (r"synology|diskstation", "Synology DSM", "nas"),
    (r"truenas", "TrueNAS", "nas"),
    (r"unraid", "Unraid", "nas"),
    (r"openmediavault", "openmediavault", "nas"),
    (r"pi-hole", "Pi-hole", "server"),
    (r"adguard", "AdGuard Home", "server"),
    (r"immich", "Immich", "server"),
    (r"owncloud", "ownCloud", "server"),
    (r"nextcloud", "Nextcloud", "server"),
    (r"jellyfin", "Jellyfin", "server"),
    (r"plex", "Plex", "server"),
    (r"portainer", "Portainer", "server"),
    (r"grafana", "Grafana", "server"),
    (r"unifi", "UniFi", "server"),
    (r"frigate", "Frigate", "server"),
    (r"node-red", "Node-RED", "server"),
    (r"zigbee2mqtt", "Zigbee2MQTT", "server"),
    (r"esphome", "ESPHome", "server"),
    (r"octoprint", "OctoPrint", "server"),
    (r"cockpit", "Cockpit", "server"),
    (r"uptime kuma", "Uptime Kuma", "server"),
    (r"vaultwarden|bitwarden", "Vaultwarden", "server"),
    (r"paperless", "Paperless", "server"),
    (r"gitea|forgejo", "Forgejo/Gitea", "server"),
    (r"nginx proxy manager", "Nginx Proxy Manager", "server"),
]


def web_pages(s: Session, entity_id: str) -> list[dict]:
    q = select(Fact).where(Fact.entity_id == entity_id, Fact.kind == "http_info", Fact.open.is_(True))
    return [f.value for f in s.scalars(q).all()]


def product(s: Session, entity_id: str) -> tuple[str, str] | None:
    import re
    for page in web_pages(s, entity_id):
        text = f"{page.get('title', '')} {page.get('server', '')}".lower()
        for pattern, name, category in PRODUCTS:
            if re.search(pattern, text):
                return name, category
    return None


def web_links(s: Session, entity_id: str) -> list[dict]:
    """Links to open the device's web interfaces: working pages first, HTTPS before HTTP."""
    links = {}
    for p in web_pages(s, entity_id):
        url, status = str(p.get("url", "")), int(p.get("status") or 0)
        loc = str(p.get("redirect", ""))
        if loc.startswith("https://") and status in (301, 302, 307, 308):
            continue  # just a redirect; the HTTPS page itself is listed from its own port
        if status and status < 500:
            title = " ".join(html.unescape(str(p.get("title") or "")).split())  # "My&nbsp;NAS"
            links[url] = {"url": url, "title": title, "secure": url.startswith("https://")}
    return sorted(links.values(), key=lambda link: (not link["secure"], not link["title"], link["url"]))


def signature(s: Session, entity_id: str) -> dict:
    facts = s.scalars(select(Fact).where(Fact.entity_id == entity_id, Fact.open.is_(True))).all()
    ports = sorted({int(f.value["port"]) for f in facts
                    if f.kind == "port_open" and str(f.value.get("port", "")).isdigit()})
    mdns = sorted({str(f.value.get("type", "")).removesuffix(".local.").removesuffix(".") for f in facts
                   if f.kind == "mdns_service"})
    roles = sorted({str(f.value.get("role")) for f in facts if f.kind == "route" and f.value.get("role")})
    return {"tcp_ports": ports, "mdns_types": [m for m in mdns if m], "roles": roles}


CATEGORIES = ("router", "switch", "access_point", "firewall", "hypervisor", "nas", "server", "computer", "phone",
              "tablet", "tv_media", "camera", "smart_plug_switch", "sensor_hub", "printer", "game_console",
              "speaker_assistant", "iot_other", "unknown")


def learn_key(s: Session, entity_id: str) -> str | None:
    """Maker (MAC prefix of a real, not randomised, MAC) + open ports. None if there's too little to go on."""
    from .identity import is_locally_administered
    from .store import IdentifierRow
    macs = [r.value for r in s.scalars(select(IdentifierRow).where(
        IdentifierRow.entity_id == entity_id, IdentifierRow.type == "mac", IdentifierRow.active.is_(True))).all()]
    ouis = sorted({m[:8] for m in macs if not is_locally_administered(m)})
    if not ouis:
        return None
    ports = ",".join(str(p) for p in signature(s, entity_id)["tcp_ports"])
    return f"oui={ouis[0]};ports={ports}"


def learned(s: Session, entity_id: str) -> tuple[str, float, str] | None:
    from .store import LearnedSignature
    key = learn_key(s, entity_id)
    row = s.get(LearnedSignature, key) if key else None
    return (row.category, 0.8, f"it looks like {row.example}, which you identified") if row else None


def classify(s: Session, entity_id: str) -> tuple[str, float, str]:
    ent = s.get(Entity, entity_id)
    if ent.user_category:
        return ent.user_category, 1.0, "you said so"
    if found := product(s, entity_id):
        name, category = found
        return category, 0.95, f"its web page says {name}"
    if hint := learned(s, entity_id):
        return hint
    if ent.type == "guest":
        return "server", 0.6, "virtual machine or container on a hypervisor"
    sig = signature(s, entity_id)
    ports, mdns, roles = set(sig["tcp_ports"]), set(sig["mdns_types"]), set(sig["roles"])
    for rule in RULES:
        if rule.role and rule.role not in roles:
            continue
        if rule.ports and not rule.ports <= ports:
            continue
        if rule.only and ports != rule.ports:
            continue
        if rule.any_ports and not (rule.any_ports & ports):
            continue
        if rule.mdns and not (rule.mdns & mdns):
            continue
        if rule.without & ports:
            continue
        if not (rule.role or rule.ports or rule.any_ports or rule.mdns):
            continue
        if rule.confidence < 0.75 and (hint := from_name(s, entity_id)):
            return hint  # a telling name ("HomePod") beats a generic port rule ("DNS server", "web services")
        if rule.confidence < 0.5 and (hint := from_vendor(s, entity_id)):
            return hint  # and the maker beats the weakest port rules
        return rule.category, rule.confidence, rule.reason
    return from_name(s, entity_id) or from_vendor(s, entity_id) or ("unknown", 0.0, "not enough information yet")


def apply_classification(s: Session, entity_id: str) -> None:
    ent = s.get(Entity, entity_id)
    cat, conf, reason = classify(s, entity_id)
    ent.category, ent.category_confidence, ent.category_reason = cat, conf, reason
