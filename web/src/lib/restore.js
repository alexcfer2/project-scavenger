// Restoring a backup: send the file, unlock it, wait for Scavenger to come back.
import { api } from './api.js';

export async function restore(file, body, code = '') {
  const r = await fetch('/api/v1/backup/upload', { method: 'POST', body: file, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/octet-stream', ...(code ? { 'X-Setup-Code': code } : {}) } });
  if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? 'The file could not be sent.');
  await api('/backup/restore', { method: 'POST', body });
  await new Promise((ok) => setTimeout(ok, 4000));
  for (let i = 0; i < 60; i += 1) {
    try { if ((await fetch('/healthz', { cache: 'no-store' })).ok) return window.location.assign('/'); } catch { /* still starting */ }
    await new Promise((ok) => setTimeout(ok, 1500));
  }
  throw new Error("The backup was restored, but Scavenger hasn't come back. Start its container again.");
}
