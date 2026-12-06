// Map layout: Internet → router → your network. Inside the network, devices are grouped under small headings
// (infrastructure, servers, smart home…) and laid out as a tidy grid. Lines only where there is a real
// relationship (no fan of lines from one point).
export const W = 196;
export const H = 60;
const GAP = 12;
const PAD = 20;
const HEAD = 40; // network title
const SECTION = 30; // section heading

export const SECTIONS = [
  ['Infrastructure', ['hypervisor', 'nas', 'router', 'switch', 'access_point', 'firewall']],
  ['Servers and apps', ['server', 'computer']],
  ['Smart home and media', ['camera', 'iot_other', 'smart_plug_switch', 'sensor_hub', 'tv_media', 'speaker_assistant',
    'printer', 'game_console']],
  ['Phones and tablets', ['phone', 'tablet']],
  ['Not identified yet', ['unknown']],
];
const sectionOf = (c) => SECTIONS.findIndex(([, cats]) => cats.includes(c));

export function layout(graph, summary, { highlight = new Set(), selected = null, maxCols = 6 } = {}) {
  const live = graph.nodes.filter((n) => n.presence !== 'absent');
  const gateway = live.find((n) => n.gateway);
  const devices = live.filter((n) => n !== gateway);
  const groups = SECTIONS.map(([title]) => ({ title, items: [] }));
  for (const n of devices) groups[Math.max(0, sectionOf(n.category))].items.push(n);
  for (const g of groups) g.items.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  const used = groups.filter((g) => g.items.length);

  const widest = Math.max(1, ...used.map((g) => g.items.length));
  const cols = Math.max(2, Math.min(maxCols, widest, Math.ceil(Math.sqrt(devices.length * 1.8))));
  const gw = PAD * 2 + cols * W + (cols - 1) * GAP;
  const dim = highlight.size > 0;
  const flags = (id) => ({ highlight: highlight.has(id), dim: dim && !highlight.has(id), selected: id === selected });

  const children = [];
  let y = HEAD;
  for (const [gi, g] of used.entries()) {
    children.push({ id: `section-${gi}`, type: 'section', parentId: 'net', draggable: false, selectable: false,
      position: { x: PAD, y }, data: { title: g.title, count: g.items.length, dim } });
    y += SECTION;
    g.items.forEach((n, i) => {
      children.push({ id: n.id, type: 'device', parentId: 'net', extent: 'parent', draggable: false,
        position: { x: PAD + (i % cols) * (W + GAP), y: y + Math.floor(i / cols) * (H + GAP) },
        data: { ...n, ...flags(n.id) } });
    });
    y += Math.ceil(g.items.length / cols) * (H + GAP) + 8;
  }
  const gh = y + PAD - GAP;
  const cx = gw / 2 - W / 2;

  const nodes = [{ id: 'internet', type: 'device', position: { x: cx, y: 0 }, draggable: false, selectable: false,
    data: { name: 'Internet', category: 'internet', kind: 'internet', dim } }];
  const edges = [];
  let top = 0;
  if (gateway) {
    nodes.push({ id: gateway.id, type: 'device', position: { x: cx, y: 100 }, draggable: false,
      data: { ...gateway, ...flags(gateway.id) } });
    edges.push({ id: 'e-internet', source: 'internet', target: gateway.id });
    top = 100;
  }
  const netLabel = summary.networks.length ? summary.networks.join(' · ') : 'Your network';
  nodes.push({ id: 'net', type: 'network', position: { x: 0, y: top + 100 }, draggable: false, selectable: false,
    width: gw, height: gh, style: `width:${gw}px;height:${gh}px`, data: { name: netLabel, count: live.length, dim } });
  edges.push({ id: 'e-net', source: gateway ? gateway.id : 'internet', target: 'net' });
  nodes.push(...children);

  const ids = new Set(nodes.map((n) => n.id));
  for (const e of graph.edges) {
    if (e.type === 'HOSTS' && ids.has(e.src) && ids.has(e.dst)) {
      edges.push({ id: `h-${e.src}-${e.dst}`, source: e.src, target: e.dst, class: 'hosts' });
    }
  }
  return { nodes, edges };
}
