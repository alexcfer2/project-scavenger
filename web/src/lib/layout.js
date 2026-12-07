// Map layout: Internet → router → one box per network (LAN, VLANs…). Remote (Tailscale) devices sit on the
// internet side, beside Internet (above it on narrow screens), and so do public addresses (Cloudflare). Inside each network, devices are grouped
// under small headings and laid out as a tidy grid. Lines only where there is a real relationship.
import { nicSpeed, portsOf } from './ports.js';
import { state as doorState, working } from './doors.js';

export const W = 196;
export const H = 60;
const GAP = 12;
const PAD = 20;
const HEAD = 44; // network title
const SECTION = 30; // section heading
const BOX_GAP = 40;

export const speed = (mbit) => (!mbit ? '' : mbit >= 1000 ? `${mbit / 1000} Gbit/s` : `${mbit} Mbit/s`);
const linkLabel = (nic, mbit) => [nic, speed(mbit)].filter(Boolean).join(' · ') || undefined;
const linkClass = (mbit) => (mbit && mbit < 1000 ? 'slow' : undefined);

export const SECTIONS = [
  ['Infrastructure', ['hypervisor', 'nas', 'router', 'switch', 'access_point', 'firewall']],
  ['Servers and apps', ['server', 'computer']],
  ['Smart home and media', ['camera', 'iot_other', 'smart_plug_switch', 'sensor_hub', 'tv_media', 'speaker_assistant',
    'printer', 'game_console']],
  ['Phones and tablets', ['phone', 'tablet']],
  ['Not identified yet', ['unknown']],
];
const sectionOf = (c) => SECTIONS.findIndex(([, cats]) => cats.includes(c));

const PLUGS = ['switch', 'access_point', 'router', 'firewall'];

// hubs: [{ hub, kids }] - a switch and what you said is plugged into it, drawn as a little tree at the top.
function networkBox(id, net, all, maxCols, flags, dim, hubs = [], wifis = []) {
  // A machine and the VMs and containers on it, framed together.
  const hosts = all.map((host) => ({ host, guests: all.filter((n) => n.host?.id === host.id) })).filter((h) => h.guests.length);
  const framed = new Set(hosts.flatMap((h) => [h.host, ...h.guests]));
  const treed = new Set([...hubs.flatMap((h) => [h.hub, ...h.kids]), ...framed, ...wifis.flatMap((w) => [w.ap, ...w.members])]);
  const devices = all.filter((n) => !treed.has(n));
  const groups = net.only ? [{ title: net.only, items: [...devices] }] : SECTIONS.map(([title]) => ({ title, items: [] }));
  if (!net.only) for (const n of devices) groups[Math.max(0, sectionOf(n.category))].items.push(n);
  for (const g of groups) g.items.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  const used = groups.filter((g) => g.items.length);
  const widest = Math.max(1, ...used.map((g) => g.items.length), ...hubs.map((h) => h.kids.length), ...hosts.map((h) => h.guests.length), ...wifis.map((w) => w.members.length));
  const cols = Math.max(1, Math.min(maxCols, widest, Math.ceil(Math.sqrt(all.length * 1.8))));
  const width = Math.max(PAD * 2 + cols * W + (cols - 1) * GAP, 260);
  const children = [];
  let y = HEAD;
  const card = (n, x, top) => children.push({ id: n.id, type: 'device', parentId: id, extent: 'parent', draggable: false, zIndex: 10,
    position: { x, y: top }, data: { ...n, ...flags(n.id) } });
  // The machine sits at the right of its frame's first row, so a line from a switch reaches it past the switch's other devices.
  const frame = ({ host, guests }) => {
    const top = y;
    const rows = Math.ceil(guests.length / cols);
    const label = cols > 1 ? 0 : H + GAP; // one column: the label goes under the machine
    children.push({ id: `${id}-f-${host.id}`, type: 'section', parentId: id, draggable: false, selectable: false, zIndex: 1,
      position: { x: PAD - 10, y: top - 10 },
      data: { frame: { width: width - 2 * PAD + 20, height: H + GAP + (label ? SECTION : 0) + rows * (H + GAP) - GAP + 20 }, dim } });
    children.push({ id: `${id}-l-${host.id}`, type: 'section', parentId: id, draggable: false, selectable: false, zIndex: 2,
      position: { x: PAD, y: top + (label || H / 2 - 10) }, data: { title: `Running on ${host.name}`, count: guests.length, dim } });
    card(host, PAD + (cols - 1) * (W + GAP), top);
    y += H + GAP + (label ? SECTION : 0);
    [...guests].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }))
      .forEach((n, i) => card({ ...n, nested: true }, PAD + (i % cols) * (W + GAP), y + Math.floor(i / cols) * (H + GAP)));
    y += rows * (H + GAP) + 18;
  };
  const shown = new Set();
  for (const { hub, kids: plugged } of hubs) {
    const mine = hosts.filter((h) => plugged.includes(h.host));
    const kids = plugged.filter((n) => !framed.has(n));
    const across = mine.length && cols > 1 ? cols - 1 : cols; // leaves the way to the frame clear
    y += 8;
    card(hub, width / 2 - W / 2, y);
    y += H + 64; // room for the lines and their speeds
    kids.forEach((n, i) => {
      const row = Math.floor(i / across);
      const inRow = Math.min(across, kids.length - row * across);
      const x0 = mine.length ? PAD : width / 2 - (inRow * (W + GAP) - GAP) / 2;
      card(n, x0 + (i % across) * (W + GAP), y + row * (H + GAP));
    });
    y += Math.ceil(kids.length / across) * (H + GAP) + 8;
    for (const h of mine) { shown.add(h); frame(h); }
  }
  for (const h of hosts) if (!shown.has(h)) { y += 8; frame(h); }
  // Each Wi-Fi is its own box in the network it belongs to, whichever network its access point is in.
  for (const w of wifis) {
    if (all.includes(w.ap) && !children.some((n) => n.id === w.ap.id)) {
      y += 8;
      card(w.ap, width / 2 - W / 2, y);
      y += H + GAP;
    }
    y += 34; // room for the line from the access point
    const height = HEAD + Math.ceil(w.members.length / cols) * (H + GAP) - GAP + 14;
    const boxW = width - 2 * PAD + 20;
    children.push({ id: w.id, type: 'network', parentId: id, draggable: false, selectable: false, zIndex: 1, position: { x: PAD - 10, y },
      width: boxW, height, style: `width:${boxW}px;height:${height}px`, data: { name: w.name, count: w.members.length, wifi: true, dim } });
    [...w.members].sort((a, b) => sectionOf(a.category) - sectionOf(b.category) || a.name.localeCompare(b.name, undefined, { numeric: true }))
      .forEach((n, i) => card(n, PAD + (i % cols) * (W + GAP), y + HEAD + Math.floor(i / cols) * (H + GAP)));
    y += height + 18;
  }
  for (const [gi, g] of used.entries()) {
    children.push({ id: `${id}-s${gi}`, type: 'section', parentId: id, draggable: false, selectable: false, zIndex: 1,
      position: { x: PAD, y }, data: { title: g.title, count: g.items.length, dim } });
    y += SECTION;
    g.items.forEach((n, i) => {
      card(n, PAD + (i % cols) * (W + GAP), y + Math.floor(i / cols) * (H + GAP));
    });
    y += Math.ceil(g.items.length / cols) * (H + GAP) + 8;
  }
  if (!used.length && !hubs.length && !hosts.length && !wifis.length) y += 24;
  const height = y + PAD - GAP;
  const label = [net.name, net.subnet, net.vlan ? `VLAN ${net.vlan}` : null].filter(Boolean).join(' · ');
  return { width, height, children, data: { name: label, count: all.filter((n) => !n.drawn).length, dim } };
}

export function layout(graph, summary, { highlight = new Set(), selected = null, maxCols = 6, remote = null, open = null, drawn = null, nics = {}, vpn = [] } = {}) {
  const wan = summary.wan;
  const live = graph.nodes.filter((n) => n.presence !== 'absent');
  const gateway = live.find((n) => n.gateway);
  const away = new Set(remote?.away ?? []); // gone out, still on Tailscale: shown in the Tailscale box instead
  const dim = highlight.size > 0;
  const flags = (id) => ({ highlight: highlight.has(id), dim: dim && !highlight.has(id), selected: id === selected });

  const nets = summary.network_details?.length ? [...summary.network_details]
    : [{ scope: '', subnet: summary.networks?.[0] ?? 'Your network', name: null, vlan: null }];
  const members = nets.map(() => []);
  for (const n of live) {
    if (n === gateway || away.has(n.id)) continue;
    if (n.type === 'guest' && !(n.networks ?? []).length) continue; // stopped VMs: listed on their host's panel
    const i = nets.findIndex((net) => (n.networks ?? []).includes(net.scope));
    members[i < 0 ? 0 : i].push({ ...n, tailscale: !!remote?.at_home[n.id], isPublic: !!open?.public[n.id] });
  }
  const loose = []; // things you drew outside any network: between the router and the networks
  for (const n of drawn?.items ?? []) {
    const i = nets.findIndex((net) => net.scope === n.network);
    if (i < 0) loose.push(n); else members[i].push(n);
  }
  const links = drawn?.links ?? [];
  const linked = (a, z) => links.find((l) => l.slice(0, 2).includes(a) && l.slice(0, 2).includes(z));
  const things = new Set([...graph.nodes, ...(drawn?.items ?? [])].map((n) => n.id));
  const plugs = (id) => portsOf(links, drawn?.ports?.[id], id, things);
  const named = !!gateway && !!nics[gateway.id]; // the router's ports are drawn, so lines needn't name them
  const cable = (nic, mbit) => (named ? speed(mbit) || undefined : linkLabel(nic, mbit));
  // Wi-Fi, assumed: once you've said how a network's one access point is plugged in, whatever else has no cable
  // must be reaching it through the air. Boxes that are always wired are left alone.
  const WIRED = [...PLUGS, 'hypervisor', 'nas'];
  // A list per network: one access point can carry several Wi-Fis, each in its own network.
  const wifis = members.map((list, m) => {
    const aps = list.filter((n) => n.category === 'access_point');
    if (aps.length !== 1) return []; // none, or no telling which
    const ap = aps[0];
    const ends = (id) => links.filter((l) => l[0] === id || l[1] === id).map((l) => (l[0] === id ? l[1] : l[0]));
    if (!ends(ap.id).length) return [];
    const found = list.filter((n) => !WIRED.includes(n.category) && !n.host && ends(n.id).every((e) => e === ap.id));
    return found.length ? [{ id: `wifi-${m}`, name: 'Wi-Fi · assumed', ap, members: found }] : [];
  });
  const trees = members.map((list, m) => {
    const taken = new Set();
    const hubs = list.filter((n) => PLUGS.includes(n.category) && !wifis[m].some((w) => w.ap === n) && (n.category === 'switch' || list.some((k) => !PLUGS.includes(k.category) && linked(n.id, k.id))) && links.some((l) => l.slice(0, 2).includes(n.id)));
    return hubs.map((hub) => {
      const kids = list.filter((n) => !hubs.includes(n) && !taken.has(n) && linked(hub.id, n.id));
      const at = Object.fromEntries(Object.entries(plugs(hub.id).ports).map(([p, e]) => [e, +p]));
      kids.sort((a, b) => at[a.id] - at[b.id]); // in port order, so lines don't cross
      kids.forEach((k) => taken.add(k));
      return { hub, kids };
    }).filter((t) => t.kids.length);
  });
  const many = nets.length > 1;
  const boxes = nets.map((net, i) => networkBox(`net-${i}`, net, members[i], many ? Math.min(maxCols, 3) : maxCols,
    flags, dim, trees[i], wifis[i]));

  // Boxes side by side, wrapping into rows on narrow screens.
  const maxRow = maxCols <= 2 ? 0 : 2600;
  const rows = [[]];
  let rowW = 0;
  for (const [i, b] of boxes.entries()) {
    if (rows.at(-1).length && rowW + BOX_GAP + b.width > maxRow) { rows.push([]); rowW = 0; }
    rows.at(-1).push(i);
    rowW += (rows.at(-1).length > 1 ? BOX_GAP : 0) + b.width;
  }
  const rowWidth = (r) => r.reduce((w, i, k) => w + boxes[i].width + (k ? BOX_GAP : 0), 0);
  const total = Math.max(...rows.map(rowWidth));
  const cx = total / 2 - W / 2;

  // The Tailscale box: at the top, moving everything else down when it's tall.
  const narrow = maxCols <= 2;
  const outside = (remote?.devices ?? []).map((d) => ({ ...d, remote: true, presence: d.online ? 'present' : 'stale' }));
  const tail = outside.length ? networkBox('net-remote', { name: 'Tailscale' }, outside, Math.min(maxCols, 3), flags, dim) : null;
  // Public addresses: one box per Cloudflare Tunnel, on the other side of Internet.
  const clouds = (open?.tunnels ?? []).map((t, i) => {
    const doors = open.doors.filter((d) => d.tunnel_id === t.id).map((d) => ({ id: d.id, name: d.hostname,
      category: 'internet', door: doorState(d), presence: 'present',
      doorWarn: !working(d) || d.protection === 'open' || d.protection === 'partly' }));
    const id = `net-public-${i}`;
    return { id, t, doors, ...networkBox(id, { name: `Cloudflare · ${t.name}`, only: 'Public addresses' }, doors,
      Math.min(maxCols, doors.length > 4 ? 3 : 2), flags, dim) };
  }).filter((c) => c.doors.length);
  // WireGuard: one box per server. Devices you said are ones at home show here only while connected.
  const vpns = vpn.map((v) => {
    const devices = v.peers.filter((p) => p.online || !p.home).map((p) => ({ ...p, remote: true, vpn: true, maybe: [], category: 'unknown',
      presence: p.online ? 'present' : 'stale' }));
    const id = `net-vpn-${v.id}`;
    return { id, v, devices, ...networkBox(id, { name: `WireGuard${vpn.length > 1 && v.machine ? ` · ${v.machine.name}` : ''}`, only: 'Devices' }, devices,
      Math.min(maxCols, 2), flags, dim) };
  }).filter((x) => x.devices.length);
  const above = [tail, ...clouds, ...vpns].filter(Boolean);
  const base = gateway ? 170 : 70; // boxes beside Internet end here, just above the home networks
  const shift = !above.length ? 0 : narrow ? above.reduce((h, b) => h + b.height + 50, 0)
    : Math.max(0, Math.max(...above.map((b) => b.height)) - base);
  const beside = (b) => shift + base - b.height;

  const internetSub = wan ? [wan.online === false ? 'Offline' : wan.online ? 'Online' : null,
    wan.latency_ms != null ? `${wan.latency_ms} ms` : null, wan.address].filter(Boolean).join(' · ') : null;
  const nodes = [{ id: 'internet', type: 'device', position: { x: cx, y: shift }, draggable: false, selectable: false,
    data: { name: 'Internet', category: 'internet', kind: 'internet', sub: internetSub, dim,
      warn: wan?.online === false } }];
  const edges = [];
  let top = 0;
  if (gateway) {
    nodes.push({ id: gateway.id, type: 'device', position: { x: cx, y: shift + 100 }, draggable: false,
      data: { ...gateway, ...flags(gateway.id), tailscale: !!remote?.at_home[gateway.id], isPublic: !!open?.public[gateway.id] } });
    edges.push({ id: 'e-internet', source: 'internet', target: gateway.id, targetHandle: 'top',
      label: cable(wan?.interface, wan?.speed_mbit), class: linkClass(wan?.speed_mbit) });
    top = 100;
  }
  let y = shift + top + 110;
  const perRow = narrow ? 2 : 5;
  loose.forEach((n, i) => {
    const inRow = Math.min(perRow, loose.length - Math.floor(i / perRow) * perRow);
    nodes.push({ id: n.id, type: 'device', draggable: false, zIndex: 10, data: { ...n, ...flags(n.id) },
      position: { x: total / 2 - (inRow * (W + BOX_GAP) - BOX_GAP) / 2 + (i % perRow) * (W + BOX_GAP), y: y + Math.floor(i / perRow) * 100 } });
  });
  y += Math.ceil(loose.length / perRow) * 120;
  const children = [];
  for (const r of rows) {
    let x = (total - rowWidth(r)) / 2;
    for (const i of r) {
      const b = boxes[i];
      nodes.push({ id: `net-${i}`, type: 'network', position: { x, y }, draggable: false, selectable: false,
        width: b.width, height: b.height, style: `width:${b.width}px;height:${b.height}px`, data: b.data });
      // The router's line goes to the switch when you said that's what it's plugged into.
      const scope = nets[i].scope;
      const via = gateway ? members[i].filter((n) => PLUGS.includes(n.category) && linked(gateway.id, n.id)) : [];
      const behind = gateway && !linked(gateway.id, scope) && loose.some((n) => linked(n.id, scope));
      for (const n of via) edges.push({ id: `e-via-${n.id}`, source: gateway.id, target: n.id, targetHandle: 'top', zIndex: 5,
        label: cable(nets[i].nic, nets[i].speed_mbit), class: linkClass(nets[i].speed_mbit) });
      if (!via.length && !behind) edges.push({ id: `e-net-${i}`, source: gateway ? gateway.id : 'internet', target: `net-${i}`, targetHandle: 'top',
        label: cable(nets[i].nic, nets[i].speed_mbit), class: linkClass(nets[i].speed_mbit) });
      children.push(...b.children);
      x += b.width + BOX_GAP;
    }
    y += Math.max(...r.map((i) => boxes[i].height)) + BOX_GAP;
  }
  if (tail) {
    nodes.push({ id: 'net-remote', type: 'network', draggable: false, selectable: false, width: tail.width,
      height: tail.height, style: `width:${tail.width}px;height:${tail.height}px`, data: { ...tail.data, remote: true },
      position: { x: narrow ? total / 2 - tail.width / 2 : cx + W + 80, y: narrow ? 0 : beside(tail) } });
    children.push(...tail.children);
    // Into the router when that's what lets them in; otherwise just from the internet.
    const intoRouter = !narrow && gateway && remote.via === gateway.id;
    edges.push({ id: 'e-remote', source: 'net-remote', sourceHandle: narrow ? 'bottom' : 'left', class: 'remote',
      target: intoRouter ? gateway.id : 'internet', targetHandle: narrow ? 'top' : 'right' });
  }
  // Each tunnel goes straight to the machines running it: through the router without opening anything on it.
  const placed = new Set([...nodes, ...children].map((n) => n.id));
  let left = cx - 80;
  let down = tail ? tail.height + 50 : 0;
  for (const c of clouds) {
    left -= c.width;
    nodes.push({ id: c.id, type: 'network', draggable: false, selectable: false, width: c.width, height: c.height,
      style: `width:${c.width}px;height:${c.height}px`, data: { ...c.data, remote: true, unit: ['address', 'addresses'] },
      position: narrow ? { x: total / 2 - c.width / 2, y: down } : { x: left, y: beside(c) } });
    children.push(...c.children);
    left -= BOX_GAP;
    down += c.height + 50;
    const machines = narrow ? [] : c.t.machines.filter((m) => placed.has(m.id));
    for (const m of machines) {
      edges.push({ id: `e-${c.id}-${m.id}`, source: c.id, sourceHandle: 'bottom', target: m.id, targetHandle: 'top',
        class: 'remote', zIndex: 5 });
    }
    if (!machines.length) {
      edges.push({ id: `e-${c.id}`, source: c.id, sourceHandle: narrow ? 'bottom' : 'right', target: 'internet',
        targetHandle: narrow ? 'top' : 'left', class: 'remote' });
    }
  }
  nodes.push(...children); // parents before children

  for (const w of wifis.flat()) {
    edges.push({ id: `e-${w.id}`, source: w.ap.id, target: w.id, targetHandle: 'top', class: 'remote', zIndex: 5 });
  }
  let right = cx + W + 80 + (tail ? tail.width + BOX_GAP : 0);
  for (const x of vpns) {
    nodes.push({ id: x.id, type: 'network', draggable: false, selectable: false, width: x.width, height: x.height,
      style: `width:${x.width}px;height:${x.height}px`, data: { ...x.data, remote: true },
      position: narrow ? { x: total / 2 - x.width / 2, y: down } : { x: right, y: beside(x) } });
    nodes.push(...x.children);
    right += x.width + BOX_GAP;
    down += x.height + 50;
    // Into the machine that runs it, when that's on the map.
    const m = !narrow && x.v.machine && nodes.some((n) => n.id === x.v.machine.id) ? x.v.machine.id : null;
    const toRouter = m && m === gateway?.id;
    edges.push({ id: `e-${x.id}`, source: x.id, sourceHandle: narrow || (m && !toRouter) ? 'bottom' : 'left', target: m ?? 'internet',
      targetHandle: narrow || (m && !toRouter) ? 'top' : 'right', class: 'remote', zIndex: 5 });
  }
  // The cables you drew, from the higher end to the lower one.
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const yOf = (n) => n.position.y + (n.parentId ? byId.get(n.parentId).position.y : 0);
  for (const [a0, z0, set] of links) {
    const mbit = nicSpeed(nics, a0) ?? nicSpeed(nics, z0) ?? set; // what a machine reports beats what was typed
    const ends = [a0, z0].map((id) => byId.get(nets.some((n) => n.scope === id) ? `net-${nets.findIndex((n) => n.scope === id)}` : id));
    if (ends.some((n) => !n) || ends[0].parentId === ends[1].id || ends[1].parentId === ends[0].id) continue;
    const [a, z] = yOf(ends[0]) <= yOf(ends[1]) ? ends : [ends[1], ends[0]];
    if (a.id === 'internet' && z.id === gateway?.id) continue;
    if (edges.some((e) => e.source === a.id && e.target === z.id)) continue; // already there
    if (a.id === gateway?.id && z.type === 'network') continue;
    edges.push({ id: `d-${a.id}-${z.id}`, source: a.id, sourceHandle: a.type === 'network' ? 'bottom' : undefined, target: z.id,
      targetHandle: 'top', zIndex: 5, label: speed(mbit) || undefined, class: linkClass(mbit) });
  }

  // Jacks: each cable ends at the port it's plugged into. Cables from above arrive at the top of a card.
  const jacks = new Map();
  const scopeOf = (n) => nets[Number(/^net-(\d+)$/.exec(n?.type === 'network' ? n.id : n?.parentId ?? '')?.[1])]?.scope;
  for (const n of nodes) {
    if (n.type !== 'device' || n.id === 'internet') continue;
    if (n.data.category === 'switch' && (drawn?.ports?.[n.id] || links.some((l) => l.slice(0, 2).includes(n.id)))) {
      const { count, ports } = plugs(n.id);
      jacks.set(n.id, Array.from({ length: count }, (_, i) => ({ key: `p${i + 1}`, label: `${i + 1}`, side: 'bottom', used: !!ports[i + 1],
        to: ports[i + 1], title: `Port ${i + 1}: ${ports[i + 1] ? byId.get(ports[i + 1])?.data.name ?? 'in use' : 'empty'}` })));
    } else if (nics[n.id]) {
      jacks.set(n.id, nics[n.id].map((p) => ({ key: `n${p.nic}`, label: p.nic, wide: true, side: n.id === gateway?.id && !p.wan ? 'bottom' : 'top',
        used: p.used, wan: p.wan, scopes: p.scopes, title: `Network port ${p.nic}${p.used ? '' : ': not in use'}` })));
    }
  }
  function jack(n, other, e, side) {
    if (n.type !== 'device' || n.id === 'internet') return null;
    const all = jacks.get(n.id) ?? [];
    let j = all.find((p) => p.to === other.id);
    if (!j && nics[n.id]) {
      const fits = all.filter((p) => (other.id === 'internet' ? p.wan : p.scopes?.includes(scopeOf(other))));
      const inUse = all.filter((p) => p.used && !p.wan);
      j = fits.length === 1 ? fits[0] : n.id !== gateway?.id && inUse.length === 1 ? inUse[0] : null; // more than one: not known which
    } else if (!j && other.type === 'device' && other.id !== 'internet' && n.data.category !== 'switch') {
      j = { key: `c${other.id}`, label: '', side, used: true, title: `Cable to ${other.data.name}` };
      jacks.set(n.id, [...all, j]);
    }
    if (!j) return null;
    j.side = side;
    j.used = true;
    if (e.class === 'slow') j.slow = true;
    if (e.label) j.title += ` · ${e.label}`;
    return `j-${j.key}`;
  }
  for (const e of edges) {
    if (e.class === 'remote') continue;
    const [a, z] = [byId.get(e.source), byId.get(e.target)];
    if (!a || !z) continue;
    e.sourceHandle = jack(a, z, e, 'bottom') ?? e.sourceHandle;
    e.targetHandle = jack(z, a, e, 'top') ?? e.targetHandle;
  }
  for (const [id, list] of jacks) {
    const n = byId.get(id);
    const some = list.length > 10 && !nics[id] ? list.filter((j) => j.used).slice(0, 10) : list; // big switches: the ports in use
    const ends = new Set(edges.flatMap((e) => [e.source === id ? e.sourceHandle : null, e.target === id ? e.targetHandle : null]));
    const keep = new Set([...some, ...list.filter((j) => ends.has(`j-${j.key}`))]);
    const free = list.filter((j) => !j.used && !keep.has(j)).length;
    n.data = { ...n.data, jacks: list.filter((j) => keep.has(j)), freeJacks: free };
  }

  // Which host runs a VM or container is shown on the card ("LXC on proxmox"), not as lines across the map.
  const span = Math.max(total, ...(narrow ? above.map((b) => b.width) : []));
  return { nodes, edges, left: (total - span) / 2, span };
}
