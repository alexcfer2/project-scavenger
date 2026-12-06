"""M2: zero-config discovery, scan runs and the API, with fake collectors (no network needed)."""

import asyncio
import ipaddress

from sqlalchemy import select

from scavenger.config import Config
from scavenger.discovery.collectors import MdnsService, OpenPort, WebPage, parse_arpsweep
from scavenger.discovery.scan import Scanner
from scavenger.discovery.scopes import Segment, is_scannable, select_segments
from scavenger.model.engine import Engine
from scavenger.model.graph import build_graph
from scavenger.model.store import Coverage, open_store

NET = ipaddress.ip_network("10.20.0.0/24")
SEG = Segment("eth0", "10.20.0.5", NET, gateway="10.20.0.1")


def seg(net: str, iface: str = "eth0") -> Segment:
    n = ipaddress.ip_network(net)
    return Segment(iface, str(next(n.hosts())), n)


def test_only_private_home_networks_are_selected():
    segs = [seg("10.20.0.0/24"), seg("192.168.100.0/22"), seg("203.0.113.0/24", "eth1"), seg("100.64.0.0/24", "eth2"),
            seg("10.0.0.0/8", "eth3")]
    chosen, notes = select_segments(segs, (), max_hosts=4096)
    assert [str(s.network) for s in chosen] == ["10.20.0.0/24", "192.168.100.0/22"]
    assert any("203.0.113.0/24" in n and "not a private" in n for n in notes)
    assert any("10.0.0.0/8" in n and "SCAVENGER_MAX_HOSTS" in n for n in notes)
    assert not is_scannable(ipaddress.ip_network("8.8.8.0/24"))


def test_subnet_setting_limits_the_scan():
    chosen, _ = select_segments([seg("10.20.0.0/24"), seg("192.168.0.0/24", "eth1")], ("192.168.0.0/16",), 4096)
    assert [s.interface for s in chosen] == ["eth1"]


def test_helper_output_is_parsed_defensively():
    out = "10.20.0.1 0C:11:22:00:00:01\n10.99.0.1 0C:11:22:00:00:02\ngarbage <script>\n10.20.0.300 AA:BB\n"
    assert parse_arpsweep(out, NET) == [("10.20.0.1", "0C:11:22:00:00:01")]


class FakeNet:
    """Stands in for the network: ARP replies, open ports, mDNS and DNS names."""

    def __init__(self, arp_fails: bool = False):
        self.hosts = {"10.20.0.1": "0C:11:22:00:00:01", "10.20.0.10": "0C:11:22:00:00:10",
                      "10.20.0.30": "0C:33:44:00:00:30"}
        self.ports = {"10.20.0.1": [22, 80, 443], "10.20.0.10": [22, 8006], "10.20.0.30": [554]}
        self.arp_fails = arp_fails

    async def arp(self, helper, iface, network, rate):  # noqa: ANN001
        if self.arp_fails:
            raise RuntimeError("cannot open raw socket")
        return list(self.hosts.items())

    async def tcp(self, ips, ports):  # noqa: ANN001
        return [OpenPort(ip, p) for ip in ips for p in self.ports.get(ip, []) if p in ports]

    async def mdns(self, seconds):  # noqa: ANN001
        return [MdnsService("10.20.0.10", "_http._tcp", "Proxmox", "pve1.local"),
                MdnsService("172.31.0.9", "_http._tcp", "elsewhere", "x.local")]  # not our network: ignored

    async def rdns(self, ips):  # noqa: ANN001
        return {"10.20.0.1": "router.lan"}

    async def web(self, targets):  # noqa: ANN001
        pages = {("10.20.0.1", 80): WebPage("10.20.0.1", 80, "http://10.20.0.1:80/", 301, "", "nginx",
                                            "https://10.20.0.1/"),
                 ("10.20.0.1", 443): WebPage("10.20.0.1", 443, "https://10.20.0.1:443/", 200, "Login | OPNsense",
                                             "OPNsense", "")}
        return [pages[t] for t in targets if t in pages]


def make_scanner(net: FakeNet) -> Scanner:
    cfg = Config(mdns_seconds=1)
    return Scanner(cfg, Engine(open_store()), segments=lambda: [SEG], arp=net.arp, tcp=net.tcp, mdns=net.mdns,
                   rdns=net.rdns, web=net.web)


def test_scan_builds_the_map_with_zero_configuration():
    sc = make_scanner(FakeNet())
    run = asyncio.run(sc.run_once())
    assert run and sc.status.devices_found == 3 and sc.status.segments == ["eth0:10.20.0.0/24"]
    with sc.engine.sessions.begin() as s:
        g = build_graph(s)
        by_name = {n["name"]: n for n in g["nodes"]}
        assert by_name["router"]["category"] == "router"  # the gateway, whatever its ports
        assert by_name["router"]["gateway"] is True
        assert by_name["pve1"]["category"] == "hypervisor"  # "pve1.local" tidied
        assert all(n["presence"] == "present" for n in g["nodes"])
        assert len(g["nodes"]) == 4  # 3 that answered + Scavenger itself; the mDNS answer from elsewhere is ignored
        me = next(n for n in g["nodes"] if n["name"] == "10.20.0.5")
        assert me["category_reason"] == "this is the machine Scavenger runs on"
        methods = {c.method: c.status for c in s.scalars(select(Coverage)).all()}
        assert methods == {"arp-sweep": "ok", "tcp-connect": "ok"}


def test_a_failed_sweep_is_recorded_and_nothing_goes_missing():
    net = FakeNet()
    sc = make_scanner(net)
    asyncio.run(sc.run_once())
    net.arp_fails = True
    for _ in range(4):
        asyncio.run(sc.run_once())
    with sc.engine.sessions.begin() as s:
        statuses = [c.status for c in s.scalars(select(Coverage).where(Coverage.method == "arp-sweep")).all()]
        assert statuses.count("failed") == 4
        assert all(n["presence"] == "present" for n in build_graph(s)["nodes"])


def test_default_gateway_is_read_from_the_routing_table(tmp_path):
    from scavenger.discovery.scopes import default_gateways
    table = tmp_path / "route"
    table.write_text("Iface\tDestination\tGateway \tFlags\n"
                     "eth0\t00000000\t0100140A\t0003\n"     # default via 10.20.0.1
                     "eth0\t0000140A\t00000000\t0001\n")    # the link route itself
    assert default_gateways(str(table)) == {"eth0": "10.20.0.1"}


def test_web_pages_name_the_product_and_give_a_link():
    sc = make_scanner(FakeNet())
    asyncio.run(sc.run_once())
    with sc.engine.sessions.begin() as s:
        from scavenger.model.insights import insights
        g = build_graph(s)
        router = next(n for n in g["nodes"] if n["name"] == "router")
        assert router["product"] == "OPNsense" and router["category"] == "router"
        assert router["web_url"] == "https://10.20.0.1:443/"  # the HTTPS page, not the redirect
        assert "admin-without-https" not in [i["rule"] for i in insights(s, g)]  # port 80 only redirects


def test_ports_are_checked_at_most_once_a_day_per_host():
    net = FakeNet()
    seen = []

    async def tcp(ips, ports):  # noqa: ANN001, ANN202
        seen.append(sorted(ips))
        return await net.tcp(ips, ports)

    sc = Scanner(Config(mdns_seconds=1), Engine(open_store()), segments=lambda: [SEG], arp=net.arp, tcp=tcp,
                 mdns=net.mdns, rdns=net.rdns, web=net.web)
    asyncio.run(sc.run_once())
    asyncio.run(sc.run_once())  # an hour later: presence only
    assert len(seen) == 1
    with sc.engine.sessions.begin() as s:  # the open ports found the first time are still known
        assert next(n for n in build_graph(s)["nodes"] if n["name"] == "pve1")["category"] == "hypervisor"


def test_port_checks_are_spread_out_per_host():
    import time

    from scavenger.discovery.collectors import tcp_connect
    t0 = time.monotonic()
    asyncio.run(tcp_connect(["127.0.0.1"], [1, 2, 3], timeout=0.2, gap=0.3))
    assert time.monotonic() - t0 >= 0.3 * 0.7 * 2  # three ports on one host: at least two pauses
