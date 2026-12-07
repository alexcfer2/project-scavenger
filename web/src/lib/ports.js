// A switch's ports. The cables (links) are the truth; the saved port numbers only say which port each one is in.
// A cable drawn by hand takes the first free port.
export const COUNTS = [4, 5, 8, 10, 12, 16, 18, 20, 24, 26, 28, 48, 52];
export const SPEEDS = [100, 1000, 2500, 5000, 10000];

// Choices made on the map that aren't saved yet: the drawing board waits for them before it opens.
export const pending = { flush: null };

// links: [[a, b, Mbit/s?]], saved: { count, ports: { '1': id } }, devices: Set of ids that can be plugged in
export function portsOf(links, saved, id, devices) {
  const cables = new Map(links.filter((l) => l[0] === id || l[1] === id)
    .map((l) => [l[0] === id ? l[1] : l[0], l[2] ?? null]).filter(([e]) => devices.has(e)));
  const ports = {};
  const left = new Set(cables.keys());
  for (const [p, e] of Object.entries(saved?.ports ?? {})) if (left.delete(e)) ports[p] = e;
  let next = 1;
  for (const e of left) {
    while (ports[next]) next += 1;
    ports[next] = e;
  }
  const speeds = Object.fromEntries(Object.entries(ports).filter(([, e]) => cables.get(e)).map(([p, e]) => [p, cables.get(e)]));
  const highest = Math.max(0, ...Object.keys(ports).map(Number));
  return { count: Math.max(saved?.count ?? 8, highest), highest, ports, speeds };
}

// The speed a machine reports for its own cable, when it has only one plugged in.
export function nicSpeed(nics, id) {
  const used = (nics?.[id] ?? []).filter((p) => p.used && !p.wan);
  return used.length === 1 ? used[0].speed_mbit ?? null : null;
}

// The links after a switch's ports were changed.
export function relink(links, id, value, devices) {
  const kept = links.filter((l) => !((l[0] === id && devices.has(l[1])) || (l[1] === id && devices.has(l[0]))));
  return [...kept, ...Object.entries(value.ports).map(([p, e]) => (value.speeds[p] ? [id, e, value.speeds[p]] : [id, e]))];
}

// What can be plugged into a switch: real boxes, not VMs and containers (they use their host's cable).
export function pluggable(things, id, value) {
  const used = new Set(Object.values(value.ports));
  return things.filter((n) => n.id !== id && (used.has(n.id) || (!n.host && n.presence !== 'absent')))
    .sort((a, b) => (b.gateway ? 1 : 0) - (a.gateway ? 1 : 0) || a.name.localeCompare(b.name, undefined, { numeric: true }));
}
