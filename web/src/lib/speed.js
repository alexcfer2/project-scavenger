// How fast this device talks to Scavenger. Runs in the browser: nothing to install.
import { api } from './api.js';

const BASE = '/api/v1/speed';
const now = () => performance.now();

async function delay() {
  const took = [];
  for (let i = 0; i < 9; i += 1) {
    const t = now();
    await fetch(`${BASE}/ping`, { cache: 'no-store' });
    took.push(now() - t);
  }
  return took.slice(1).sort((a, b) => a - b)[4];
}

// Counts bytes for `ms`, ignoring the first second while connections get going.
function counter(ms, tell) {
  const began = now();
  let counted = 0;
  let first = null;
  let last = began;
  const mbit = () => (first && last - first > 200 ? (counted * 8) / 1000 / (last - first) : 0);
  return {
    add(n) {
      const t = now();
      if (t - began > 1000) {
        if (first) counted += n; else first = t;
        last = t;
        tell(mbit());
      }
      return t - began < ms;
    },
    going: () => now() - began < ms,
    mbit,
  };
}

async function download(tell) {
  const c = counter(7000, tell);
  const worker = async () => {
    while (c.going()) {
      const r = await fetch(`${BASE}/down`, { cache: 'no-store' });
      if (!r.ok) throw new Error('The test stopped. Try again.');
      const reader = r.body.getReader();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        if (!c.add(value.length)) { await reader.cancel(); return; }
      }
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  return c.mbit();
}

async function upload(tell) {
  const c = counter(6000, tell);
  const bytes = new Uint8Array(2 * 1024 * 1024);
  for (let i = 0; i < bytes.length; i += 65536) crypto.getRandomValues(bytes.subarray(i, i + 65536));
  const blob = new Blob([bytes]);
  const send = () => new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    let sent = 0;
    x.open('POST', `${BASE}/up`);
    x.upload.onprogress = (e) => { c.add(e.loaded - sent); sent = e.loaded; };
    x.onload = () => (x.status === 200 ? resolve() : reject(new Error('The test stopped. Try again.')));
    x.onerror = () => reject(new Error('The connection dropped. Try again.'));
    x.send(blob);
  });
  const worker = async () => { while (c.going()) await send(); };
  await Promise.all([worker(), worker(), worker()]);
  return c.mbit();
}

export async function testSpeed(tell) {
  await api('/speed/start', { method: 'POST' });
  tell('Checking the delay…', 0);
  const ping = await delay();
  const down = await download((m) => tell('Downloading…', m));
  const up = await upload((m) => tell('Uploading…', m));
  return api('/speed/done', { method: 'POST', body: { ping, down, up, entity_id: me() } });
}

// Which device this browser is on, once you've said.
export function me(id) {
  try {
    if (id) localStorage.setItem('scavenger-me', id);
    return localStorage.getItem('scavenger-me') || null;
  } catch { return id ?? null; }
}

export const mbits = (m) => (m >= 1000 ? `${(m / 1000).toFixed(1)} Gbit/s` : `${Math.round(m)} Mbit/s`);
export const millis = (m) => (m == null ? '–' : m < 10 ? `${m.toFixed(1)} ms` : `${Math.round(m)} ms`);
