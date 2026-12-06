// Map layout: Internet → router → your network, with devices laid out inside the network as a tidy grid.
// Lines only where there is a real relationship (no fan of lines from one point).
export const W = 184;
export const H = 60;
const GAP = 14;
const PAD = 20;
const HEAD = 34;

const ORDER = ['hypervisor', 'nas', 'server', 'computer', 'printer', 'tv_media', 'camera', 'phone', 'tablet',
  'smart_plug_switch', 'sensor_hub', 'iot_other', 'unknown'];
const rank = (c) => { const i = ORDER.indexOf(c); return i < 0 ? ORDER.length - 1 : i; };

export function layout(graph, summary, { highlight = new Set(), selected = null, maxCols = 6 } = {}) {
  const live = graph.nodes.filter((n) => n.presence !== 'absent');
  const gateway = live.find((n) => n.category === 'router' && /gateway/.test(n.category_reason))
    ?? live.find((n) => n.category === 'router');
  const devices = live.filter((n) => n !== gateway)
    .sort((a, b) => rank(a.category) - rank(b.category) || a.name.localeCompare(b.name));

  const cols = Math.max(2, Math.min(maxCols, Math.ceil(Math.sqrt(devices.length * 1.6))));
  const rows = Math.max(1, Math.ceil(devices.length / cols));
  const gw = PAD * 2 + cols * W + (cols - 1) * GAP;
  const gh = HEAD + PAD + rows * H + (rows - 1) * GAP + PAD;
  const cx = gw / 2 - W / 2;
  const dim = highlight.size > 0;
  const flags = (id) => ({ highlight: highlight.has(id), dim: dim && !highlight.has(id), selected: id === selected });

  const nodes = [
    { id: 'internet', type: 'device', position: { x: cx, y: 0 }, draggable: false, selectable: false,
      data: { name: 'Internet', category: 'internet', kind: 'internet', dim } },
  ];
  const edges = [];
  let y = 0;
  if (gateway) {
    nodes.push({ id: gateway.id, type: 'device', position: { x: cx, y: 100 }, draggable: false,
      data: { ...gateway, ...flags(gateway.id) } });
    edges.push({ id: 'e-internet', source: 'internet', target: gateway.id });
    y = 100;
  }
  const netLabel = summary.networks.length ? summary.networks.join(' · ') : 'Your network';
  nodes.push({ id: 'net', type: 'network', position: { x: 0, y: y + 100 }, draggable: false, selectable: false,
    width: gw, height: gh, style: `width:${gw}px;height:${gh}px`,
    data: { name: netLabel, count: live.length, dim } });
  edges.push({ id: 'e-net', source: gateway ? gateway.id : 'internet', target: 'net' });

  devices.forEach((n, i) => {
    const c = i % cols;
    const r = Math.floor(i / cols);
    nodes.push({ id: n.id, type: 'device', parentId: 'net', extent: 'parent', draggable: false,
      position: { x: PAD + c * (W + GAP), y: HEAD + PAD + r * (H + GAP) }, data: { ...n, ...flags(n.id) } });
  });
  const ids = new Set(nodes.map((n) => n.id));
  for (const e of graph.edges) {
    if (e.type === 'HOSTS' && ids.has(e.src) && ids.has(e.dst)) {
      edges.push({ id: `h-${e.src}-${e.dst}`, source: e.src, target: e.dst, animated: false, class: 'hosts' });
    }
  }
  return { nodes, edges };
}
