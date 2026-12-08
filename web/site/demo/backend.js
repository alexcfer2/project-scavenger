// Stands in for Scavenger's server in the demo: the saved answers about a made-up home, plus just enough behaviour to
// play with. Everything happens in the visitor's browser and is gone on reload. Nothing is sent anywhere.
import { relink } from '../../src/lib/ports.js';
import saved from './fixtures.json';

const OFF = "That's switched off in the demo.";
const late = Date.now() - Date.parse(saved.taken); // so "5 minutes ago" stays 5 minutes ago

function freshen(v) {
  if (typeof v === 'string') return /^\d{4}-\d\d-\d\dT\d\d:/.test(v) ? new Date(Date.parse(/Z|[+-]\d\d:\d\d$/.test(v) ? v : `${v}Z`) + late).toISOString() : v;
  if (Array.isArray(v)) return v.map(freshen);
  if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, freshen(x)]));
  return v;
}
const db = freshen(saved.answers);
for (const [path, x] of Object.entries(db)) if (path.includes('?hours=')) for (const p of x.points) p.t += Math.round(late / 1000);

const home = db['/home'];
const design = db['/design'];
const board = db['/design/board'];
const nodes = home.graph.nodes;
const fixed = design.findings.filter((f) => /^(rule|public|unprotected|nopublic)/.test(f.key));
const ignored = new Set();
let hidden = [];

class Refused extends Error {}
const refuse = (why = OFF) => { throw new Refused(why); };

// What's different from the design, as the real thing would say it.
function findings() {
  const out = [];
  const name = (id) => board.networks.find((n) => n.id === id)?.name ?? 'another network';
  const put = new Map(board.items.map((i) => [i.id, i]));
  for (const n of nodes) {
    const i = put.get(n.id);
    if (!i) out.push({ key: `unexpected:${n.id}`, state: 'unexpected', title: `${n.name} isn't in your design`, explanation: "A device Scavenger found that your design doesn't include.", entities: [n.id], actions: ['add', 'ignore'] });
    else if (i.network && !n.gateway && n.networks.length && !n.networks.includes(i.network)) {
      out.push({ key: `misplaced:${n.id}`, state: 'misplaced', title: `${n.name} is on ${name(n.networks[0])}`, explanation: `Your design has it on ${name(i.network)}.`, entities: [n.id], actions: ['update', 'ignore'] });
    }
  }
  for (const n of board.networks.filter((x) => x.new)) out.push({ key: `build:${n.id}`, state: 'plan', title: `Create the network ${n.name}`, explanation: `${n.vlan ? `VLAN ${n.vlan}. ` : ''}It's in your design but Scavenger can't see it yet.`, entities: [], actions: ['ignore'] });
  for (const i of board.items.filter((x) => x.new && x.status === 'plan')) out.push({ key: `todo:${i.id}`, state: 'plan', title: `Add ${i.name}`, explanation: 'You plan to add it.', entities: [], actions: ['done', 'ignore'] });
  return [...out, ...fixed].filter((f) => !ignored.has(f.key));
}

function settle() {
  const real = new Set(board.networks.filter((n) => !n.new).map((n) => n.id));
  const drawn = board.items.filter((i) => i.new && i.status === 'have');
  const ids = new Set([...nodes.map((n) => n.id), ...drawn.map((i) => i.id), ...real, 'internet']);
  home.drawn = {
    items: drawn.map((i) => ({ id: i.id, name: i.name, category: i.category, drawn: true, presence: 'present', network: real.has(i.network) ? i.network : null })),
    links: board.links.filter((l) => ids.has(l[0]) && ids.has(l[1])), ports: board.ports,
  };
  board.spare = nodes.filter((n) => !board.items.some((i) => i.id === n.id)).map((n) => ({ id: n.id, new: false, name: n.name, category: n.category, host: n.host, gateway: n.gateway, presence: n.presence, network: n.networks[0] ?? null, x: null, y: null }));
  design.version = board.version;
  design.devices = board.items.length;
  design.findings = findings();
  home.design = { exists: true, version: board.version, findings: design.findings };
  return design;
}
const changed = () => { board.version += 1; return settle(); };

function saveBoard(b) {
  const before = new Map([...board.items, ...board.spare].map((i) => [i.id, i]));
  const nets = new Map([...board.networks, ...board.spare_networks].map((n) => [n.id, n]));
  board.items = b.items.map((i) => ({ presence: 'present', gateway: false, ...before.get(i.id), ...i, network: i.network ?? null, new: i.id.startsWith('new:') }));
  board.networks = b.networks.map((n) => ({ subnet: null, ...nets.get(n.id), ...n, new: n.id.startsWith('new:') }));
  board.spare_networks = [...nets.values()].filter((n) => !n.new && !b.networks.some((x) => x.id === n.id));
  board.links = b.links;
  board.ports = b.ports;
  board.internet = b.internet;
  return changed();
}

function act({ key, action }) {
  const [kind, ...rest] = key.split(':');
  const id = rest.join(':');
  const item = board.items.find((i) => i.id === id);
  const node = nodes.find((n) => n.id === id);
  if (action === 'ignore') ignored.add(key);
  else if (action === 'add' && kind === 'unexpected' && node) board.items.push({ ...board.spare.find((x) => x.id === id) });
  else if (action === 'update' && kind === 'misplaced' && item) Object.assign(item, { network: node.networks[0], x: null, y: null });
  else if (action === 'done' && kind === 'todo' && item) item.status = 'have';
  else refuse();
  return changed();
}

function answer(method, path, body) {
  if (method === 'GET') {
    const found = db[path.replace('hours=720', 'hours=168')];
    return found ?? refuse();
  }
  let m;
  if (path === '/design/board' && method === 'PUT') return saveBoard(body);
  if (path === '/design/act') return act(body);
  if (path === '/design' && method === 'PATCH') {
    for (const n of design.networks) if (body.roles?.[n.scope]) n.role = body.roles[n.scope];
    for (const r of design.rules) if (r.id in (body.rules ?? {})) r.enabled = body.rules[r.id];
    return changed();
  }
  if ((m = /^\/design\/ports\/(.+)$/.exec(path))) {
    const id = decodeURIComponent(m[1]);
    const devices = new Set([...nodes, ...board.items].map((n) => n.id));
    board.links = relink(board.links, id, { ports: body.ports, speeds: body.speeds ?? {} }, devices);
    board.ports[id] = { count: body.count, ports: body.ports };
    return changed();
  }
  if ((m = /^\/design\/devices\/(.+)$/.exec(path))) { db[`/devices/${m[1]}`].design.expect = body.expect; return design; }
  if ((m = /^\/devices\/(.+)$/.exec(path)) && method === 'PATCH') {
    const n = nodes.find((x) => x.id === m[1]) ?? refuse();
    const d = db[path];
    if (body.name) n.name = d.name = d.label = body.name;
    if (body.category) Object.assign(d, { category: n.category = body.category, user_category: body.category, category_reason: 'you said so' });
    for (const i of board.items) if (i.id === n.id) Object.assign(i, { name: n.name, category: n.category });
    settle();
    return d;
  }
  if (path === '/insights/dismiss') {
    hidden = [...hidden, ...home.insights.filter((i) => i.rule === body.rule)];
    home.insights = home.insights.filter((i) => i.rule !== body.rule);
    home.dismissed = hidden.length;
    return {};
  }
  if (path === '/insights/restore') {
    home.insights = [...hidden, ...home.insights];
    hidden = [];
    home.dismissed = 0;
    return {};
  }
  if (path === '/health' && method === 'PATCH') {
    Object.assign(db['/health'], body);
    home.health = db['/health'].ping ? db['/health'].devices : {};
    return db['/health'];
  }
  if (path === '/scans' || path === '/logout') return {};
  return refuse();
}

export function start() {
  settle();
  const real = window.fetch.bind(window);
  window.fetch = async (url, options = {}) => {
    const path = String(url);
    if (path === '/healthz') return new Response('{}');
    if (!path.startsWith('/api/v1')) return real(url, options);
    await new Promise((ok) => setTimeout(ok, 80));
    let status = 200;
    let data;
    try {
      const body = typeof options.body === 'string' ? JSON.parse(options.body) : undefined;
      data = answer(options.method ?? 'GET', path.slice(7), body);
    } catch (e) {
      if (!(e instanceof Refused)) console.error(e);
      status = 400;
      data = { detail: e instanceof Refused ? e.message : OFF };
    }
    return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
  };
}
