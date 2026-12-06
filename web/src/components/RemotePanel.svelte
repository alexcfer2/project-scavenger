<script>
  // A device that's on Tailscale but not at home.
  import { api } from '../lib/api.js';
  import { ago, iconPath, label } from '../lib/devices.js';
  let { device: d, onclose, onopen, onchange } = $props();
  let busy = $state(false);
  let error = $state('');

  async function same(entity) {
    busy = true;
    error = '';
    try {
      await api(`/remote/${encodeURIComponent(d.id.slice(3))}/same`, { method: 'POST', body: { entity_id: entity } });
      await onchange?.();
      if (entity) onopen?.(entity);
    } catch (e) {
      error = e.message;
    }
    busy = false;
  }
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <div class="row head">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d={iconPath(d.category)} /></svg>
    <div><h2>{d.name}</h2><div class="muted small">{label(d.category)} · on Tailscale</div></div>
  </div>
  {#if d.maybe.length}
    <div class="ask">
      <b>Is this the same device as one at home?</b>
      {#each d.maybe as m (m.id)}<button disabled={busy} onclick={() => same(m.id)}>Yes, it's {m.name}</button>{/each}
      <button class="ghost" disabled={busy} onclick={() => same(null)}>No, it's a different device</button>
    </div>
  {/if}
  {#if d.home}
    <button class="ghost left" onclick={() => onopen?.(d.home.id)}>At home it's {d.home.name} ›</button>
    <button class="ghost left small" disabled={busy} onclick={() => same(null)}>That's not the same device</button>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
  <dl>
    <dt>Status</dt><dd>{d.online ? 'Online now' : d.last_seen ? `Offline · last seen ${ago(d.last_seen)}` : 'Offline'}</dd>
    {#if d.address}<dt>Tailscale address</dt><dd class="mono">{d.address}</dd>{/if}
    {#if d.os}<dt>System</dt><dd>{d.os}</dd>{/if}
    {#if d.expires}<dt>Login expires</dt><dd>{new Date(d.expires).toLocaleDateString()}</dd>{/if}
    {#if d.external}<dt>Shared</dt><dd>Shared with you by someone else</dd>{/if}
  </dl>
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  .head { gap: 12px; margin-bottom: 16px; }
  .head svg { width: 32px; height: 32px; fill: none; stroke: var(--accent); stroke-width: 1.5; stroke-linecap: round;
              stroke-linejoin: round; flex: none; }
  h2 { overflow-wrap: anywhere; }
  .ask { background: var(--accent-soft); border-radius: var(--r); padding: 12px; display: flex; flex-direction: column;
         gap: 8px; margin-bottom: 16px; }
  .left { padding-left: 0; display: block; text-align: left; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 8px 16px; margin: 12px 0 0; }
  dt { font-size: 12px; color: var(--text-2); }
  dd { margin: 0; overflow-wrap: anywhere; }
</style>
