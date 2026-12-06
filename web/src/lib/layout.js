// Map layout: Internet → router → one box per network (LAN, VLANs…). Remote (Tailscale) devices sit on the
// internet side, beside Internet (above it on narrow screens), and so do public addresses (Cloudflare). Inside each network, devices are grouped
// under small headings and laid out as a tidy grid. Lines only where there is a real relationship.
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

function networkBox(id, net, devices, maxCols, flags, dim) {
  const groups = net.only ? [{ title: net.only, items: [...devices] }] : SECTIONS.map(([title]) => ({ title, items: [] }));
  if (!net.only) for (const n of devices) groups[Math.max(0, sectionOf(n.category))].items.push(n);
  for (const g of groups) g.items.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  const used = groups.filter((g) => g.items.length);
  const widest = Math.max(1, ...used.map((g) => g.items.length));
  const cols = Math.max(1, Math.min(maxCols, widest, Math.ceil(Math.sqrt(devices.length * 1.8))));
  const width = Math.max(PAD * 2 + cols * W + (cols - 1) * GAP, 260);
  const children = [];
  let y = HEAD;
  for (const [gi, g] of used.entries()) {
    children.push({ id: `${id}-s${gi}`, type: 'section', parentId: id, draggable: false, selectable: false,
      position: { x: PAD, y }, data: { title: g.title, count: g.items.length, dim } });
    y += SECTION;
    g.items.forEach((n, i) => {
      children.push({ id: n.id, type: 'device', parentId: id, extent: 'parent', draggable: false,
        position: { x: PAD + (i % cols) * (W + GAP), y: y + Math.floor(i / cols) * (H + GAP) },
        data: { ...n, ...flags(n.id) } });
    });
    y += Math.ceil(g.items.length / cols) * (H + GAP) + 8;
  }
  if (!used.length) y += 24;
  const height = y + PAD - GAP;
  const label = [net.name, net.subnet, net.vlan ? `VLAN ${net.vlan}` : null].filter(Boolean).join(' · ');
  return { width, height, children, data: { name: label, count: devices.length, dim } };
}

export function layout(graph, summary, { highlight = new Set(), selected = null, maxCols = 6, remote = null, open = null } = {}) {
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
  const many = nets.length > 1;
  const boxes = nets.map((net, i) => networkBox(`net-${i}`, net, members[i], many ? Math.min(maxCols, 3) : maxCols,
    flags, dim));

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
  // Public addresses (Cloudflare Tunnels): the other side of Internet.
  const doors = (open?.doors ?? []).map((d) => ({ id: d.id, name: d.hostname, category: 'internet', door: doorState(d),
    doorWarn: !working(d) || d.protection === 'open' || d.protection === 'partly', presence: 'present' }));
  const cloud = doors.length ? networkBox('net-public', { name: 'Cloudflare', only: 'Public addresses' }, doors,
    Math.min(maxCols, doors.length > 4 ? 3 : 2), flags, dim) : null;
  const above = [tail, cloud].filter(Boolean);
  const shift = !above.length ? 0 : narrow ? above.reduce((h, b) => h + b.height + 50, 0)
    : Math.max(0, Math.max(...above.map((b) => b.height)) - (gateway ? 170 : 70));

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
      label: linkLabel(wan?.interface, wan?.speed_mbit) });
    top = 100;
  }
  let y = shift + top + 110;
  const children = [];
  for (const r of rows) {
    let x = (total - rowWidth(r)) / 2;
    for (const i of r) {
      const b = boxes[i];
      nodes.push({ id: `net-${i}`, type: 'network', position: { x, y }, draggable: false, selectable: false,
        width: b.width, height: b.height, style: `width:${b.width}px;height:${b.height}px`, data: b.data });
      edges.push({ id: `e-net-${i}`, source: gateway ? gateway.id : 'internet', target: `net-${i}`, targetHandle: 'top',
        label: linkLabel(nets[i].nic, nets[i].speed_mbit), class: linkClass(nets[i].speed_mbit) });
      children.push(...b.children);
      x += b.width + BOX_GAP;
    }
    y += Math.max(...r.map((i) => boxes[i].height)) + BOX_GAP;
  }
  if (tail) {
    nodes.push({ id: 'net-remote', type: 'network', draggable: false, selectable: false, width: tail.width,
      height: tail.height, style: `width:${tail.width}px;height:${tail.height}px`, data: { ...tail.data, remote: true },
      position: { x: narrow ? total / 2 - tail.width / 2 : cx + W + 80, y: 0 } });
    children.push(...tail.children);
    // Into the router when that's what lets them in; otherwise just from the internet.
    const intoRouter = !narrow && gateway && remote.via === gateway.id;
    edges.push({ id: 'e-remote', source: 'net-remote', sourceHandle: narrow ? 'bottom' : 'left', class: 'remote',
      target: intoRouter ? gateway.id : 'internet', targetHandle: narrow ? 'top' : 'right' });
  }
  if (cloud) {
    nodes.push({ id: 'net-public', type: 'network', draggable: false, selectable: false, width: cloud.width,
      height: cloud.height, style: `width:${cloud.width}px;height:${cloud.height}px`,
      data: { ...cloud.data, remote: true, unit: ['address', 'addresses'] },
      position: narrow ? { x: total / 2 - cloud.width / 2, y: tail ? tail.height + 50 : 0 }
        : { x: cx - 80 - cloud.width, y: 0 } });
    children.push(...cloud.children);
    // Straight to each machine running a tunnel: it passes through the router without opening anything on it.
    const placed = new Set([...nodes, ...children].map((n) => n.id));
    const machines = new Set(narrow ? [] : open.tunnels.filter((t) => t.doors && t.machine && placed.has(t.machine.id))
      .map((t) => t.machine.id));
    for (const m of machines) {
      edges.push({ id: `e-tunnel-${m}`, source: 'net-public', sourceHandle: 'bottom', target: m, targetHandle: 'top',
        class: 'remote', zIndex: 5 });
    }
    if (!machines.size) {
      edges.push({ id: 'e-public', source: 'net-public', sourceHandle: narrow ? 'bottom' : 'right', target: 'internet',
        targetHandle: narrow ? 'top' : 'left', class: 'remote' });
    }
  }
  nodes.push(...children); // parents before children

  // Which host runs a VM or container is shown on the card ("LXC on proxmox"), not as lines across the map.
  const span = Math.max(total, ...(narrow ? above.map((b) => b.width) : []));
  return { nodes, edges, left: (total - span) / 2, span };
}
