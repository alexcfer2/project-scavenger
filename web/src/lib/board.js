// The drawing board's geometry. A device's x,y is inside its network's box, or on the board when it's in none.
// Boxes keep their devices on a tidy grid and grow to fit.
import { SECTIONS, speed } from './layout.js';

export const W = 196;
export const H = 60;
const GAP = 14;
const PAD = 20;
const HEAD = 48;
const COLS = 3;

const rank = (i) => SECTIONS.findIndex(([, cats]) => cats.includes(i.category));
export const inside = (b, id) => b.items.filter((i) => i.network === id && i.x != null);
const slotX = (c) => PAD + c * (W + GAP);
const slotY = (r) => HEAD + r * (H + GAP);
const colOf = (x) => Math.round((x - PAD) / (W + GAP));
const rowOf = (y) => Math.round((y - HEAD) / (H + GAP));

export function size(b, id) {
  const kids = inside(b, id);
  const cols = Math.max(2, ...kids.map((k) => colOf(k.x) + 1));
  const rows = Math.max(1, ...kids.map((k) => rowOf(k.y) + 1));
  return { width: PAD * 2 + cols * (W + GAP) - GAP, height: slotY(rows) - GAP + PAD + 12 };
}

// Put an item into a box at the free spot nearest to x,y, or simply the next free one.
export function place(b, item, id, x = null, y = null) {
  const others = inside(b, id).filter((k) => k.id !== item.id);
  const cols = Math.max(COLS, ...others.map((k) => colOf(k.x) + 1));
  const rows = Math.max(0, ...others.map((k) => rowOf(k.y) + 1));
  const taken = new Set(others.map((k) => `${colOf(k.x)},${rowOf(k.y)}`));
  let best = null;
  for (let r = 0; r <= rows; r += 1) {
    for (let c = 0; c < cols; c += 1) {
      if (taken.has(`${c},${r}`)) continue;
      const d = x == null ? r * cols + c : (slotX(c) - x) ** 2 + (slotY(r) - y) ** 2;
      if (!best || d < best.d) best = { c, r, d };
    }
  }
  Object.assign(item, { network: id, x: slotX(best.c), y: slotY(best.r) });
}

const find = (b, id) => (id === 'internet' ? { ...b.internet, id } : b.networks.find((n) => n.id === id) ?? b.items.find((i) => i.id === id));

// Where something is on the board: {x, y, width, height}
export function rect(b, id) {
  const n = find(b, id);
  if (!n) return null;
  if (b.networks.includes(n)) return { x: n.x, y: n.y, ...size(b, id) };
  const box = n.network ? b.networks.find((k) => k.id === n.network) : null;
  return { x: n.x + (box?.x ?? 0), y: n.y + (box?.y ?? 0), width: W, height: H };
}
const mid = (r) => ({ x: r.x + r.width / 2, y: r.y + r.height / 2 });

export function boxAt(b, p) {
  return b.networks.findLast((n) => {
    const r = rect(b, n.id);
    return p.x >= r.x && p.x <= r.x + r.width && p.y >= r.y && p.y <= r.y + r.height;
  })?.id ?? null;
}

// Which sides a line should leave from and arrive at.
export function sides(a, z) {
  const below = z.y >= a.y + a.height;
  const above = z.y + z.height <= a.y;
  if (below) return ['bottom', 'top'];
  if (above) return ['top', 'bottom'];
  return mid(z).x >= mid(a).x ? ['right', 'left'] : ['left', 'right'];
}
function anchor(r, side) {
  const m = mid(r);
  return side === 'top' ? { x: m.x, y: r.y } : side === 'bottom' ? { x: m.x, y: r.y + r.height }
    : side === 'left' ? { x: r.x, y: m.y } : { x: r.x + r.width, y: m.y };
}

// The line something was dropped on, if any.
export function linkAt(b, p, not) {
  let best = null;
  for (const l of b.links) {
    if (l.includes(not)) continue;
    const [a, z] = l.slice(0, 2).map((id) => rect(b, id));
    const [sa, sz] = sides(a, z);
    const s = anchor(a, sa);
    const e = anchor(z, sz);
    const len = (e.x - s.x) ** 2 + (e.y - s.y) ** 2;
    const t = len ? ((p.x - s.x) * (e.x - s.x) + (p.y - s.y) * (e.y - s.y)) / len : 0;
    if (t < 0 || t > 1) continue;
    const d = Math.hypot(p.x - s.x - t * (e.x - s.x), p.y - s.y - t * (e.y - s.y));
    if (d < 34 && (!best || d < best.d)) best = { l, d };
  }
  return best?.l ?? null;
}

export const JOINS = ['switch', 'access_point', 'router', 'firewall']; // things other things plug into

// The card something is held over, when dropping it there would connect the two.
export function cardAt(b, item, p) {
  return b.items.find((k) => {
    if (k.id === item.id || (!JOINS.includes(k.category) && !JOINS.includes(item.category))) return false;
    const r = rect(b, k.id);
    return Math.abs(r.x - p.x) < W * 0.55 && Math.abs(r.y - p.y) < H * 0.6;
  }) ?? null;
}

// What the router itself reports for this line, if it's one of the router's.
export function measured(b, [a, z]) {
  const gw = b.items.find((i) => i.gateway)?.id;
  const other = !gw ? null : a === gw ? z : z === gw ? a : null;
  const id = b.items.find((i) => i.id === other)?.network ?? other;
  return b.networks.find((n) => n.id === id)?.speed_mbit ?? null;
}

// Drop an item with its top-left at x,y: into the box under it, or loose.
export function drop(b, item, x, y) {
  const id = boxAt(b, { x: x + W / 2, y: y + H / 2 });
  if (!id) return Object.assign(item, { network: null, x, y });
  const n = b.networks.find((k) => k.id === id);
  return place(b, item, id, x - n.x, y - n.y);
}

// Give everything without a place one. Runs on a board opened for the first time and for later arrivals.
export function settle(b) {
  for (const n of b.networks) {
    const homeless = b.items.filter((i) => i.network === n.id && i.x == null);
    homeless.sort((p, q) => rank(p) - rank(q) || p.name.localeCompare(q.name, undefined, { numeric: true }));
    for (const i of homeless) place(b, i, n.id);
  }
  let right = Math.max(0, ...b.networks.filter((n) => n.x != null).map((n) => n.x + size(b, n.id).width + 50));
  for (const n of b.networks) {
    if (n.x != null) continue;
    Object.assign(n, { x: right, y: 320 });
    right += size(b, n.id).width + 50;
  }
  const centre = Math.max(0, right - 50) / 2 - W / 2;
  if (b.internet.x == null) Object.assign(b.internet, { x: centre, y: 0 });
  const gw = b.items.find((i) => i.gateway && i.x == null && !i.network);
  if (gw) Object.assign(gw, { x: centre, y: 140 });
  const loose = b.items.filter((i) => i.x == null);
  const bottom = Math.max(240, ...b.networks.map((n) => n.y + size(b, n.id).height), ...b.items.filter((i) => !i.network && i.x != null).map((i) => i.y + H)) + 50;
  loose.forEach((i, k) => Object.assign(i, { network: null, x: (k % 6) * (W + GAP), y: bottom + Math.floor(k / 6) * (H + GAP) }));
  return b;
}

export function removeThing(b, id) {
  const n = b.networks.find((k) => k.id === id);
  if (n) { // its devices stay, on the board
    for (const i of b.items) if (i.network === id) Object.assign(i, { network: null, x: n.x + i.x, y: n.y + i.y });
    b.networks = b.networks.filter((k) => k !== n);
  }
  b.items = b.items.filter((i) => i.id !== id);
  // Taking out something that sits between two others joins them again.
  const ends = b.links.filter((l) => l.includes(id)).map((l) => (l[0] === id ? l[1] : l[0]));
  b.links = b.links.filter((l) => !l.includes(id));
  if (!n && ends.length === 2) connect(b, ends[0], ends[1]);
}

export function connect(b, a, z) {
  if (a === z || b.links.some((l) => l.includes(a) && l.includes(z))) return;
  b.links.push([a, z]);
}

// Nodes and lines for the canvas. Measurements carry over so nothing flickers between changes.
export function canvas(b, known, selected) {
  const dims = (id, d) => ({ ...d, style: `width:${d.width}px;height:${d.height}px`, measured: known.has(id) ? d : undefined });
  const nodes = [
    ...b.networks.map((n) => ({ id: n.id, type: 'network', position: { x: n.x, y: n.y }, dragHandle: '.head', zIndex: 0,
      ...dims(n.id, size(b, n.id)), data: { ...n, count: inside(b, n.id).length } })),
    { id: 'internet', type: 'device', position: { ...b.internet }, zIndex: 10, ...dims('internet', { width: W, height: H }),
      data: { name: 'Internet', category: 'internet' } },
    ...b.items.map((i) => ({ id: i.id, type: 'device', position: { x: i.x, y: i.y }, parentId: i.network ?? undefined, zIndex: 10,
      ...dims(i.id, { width: W, height: H }), data: { ...i } })),
  ];
  const edges = b.links.map(([a, z, set]) => {
    const mbit = measured(b, [a, z]) ?? set;
    const mine = a === selected || z === selected; // its own lines come to the front
    const [sourceHandle, targetHandle] = sides(rect(b, a), rect(b, z));
    return { id: `l|${a}|${z}`, source: a, target: z, sourceHandle, targetHandle, type: 'straight', zIndex: mine ? 20 : 5,
      interactionWidth: 28, label: speed(mbit) || undefined, class: mine ? 'picked' : mbit && mbit < 1000 ? 'slow' : '' };
  });
  return { nodes, edges };
}
