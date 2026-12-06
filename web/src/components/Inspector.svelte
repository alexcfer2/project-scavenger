<script>
  import { api } from '../lib/api.js';
  import { ago, iconPath, label } from '../lib/devices.js';
  let { id, onclose } = $props();

  let d = $state(null);
  let error = $state('');
  $effect(() => {
    d = null;
    error = '';
    api(`/devices/${id}`).then((r) => (d = r)).catch((e) => (error = e.message));
  });
  const SOURCES = { 'arp-sweep': 'network sweep', 'tcp-connect': 'port check', mdns: 'mDNS', dns: 'DNS',
    routes: 'routing table', proxmox: 'Proxmox' };
</script>

<aside class="card inspector">
  <div class="row top">
    <button class="ghost back" onclick={onclose} aria-label="Close">‹ Back</button>
  </div>
  {#if error}
    <p class="error">{error}</p>
  {:else if !d}
    <p class="muted">Loading…</p>
  {:else}
    <div class="row head">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d={iconPath(d.category)} /></svg>
      <div>
        <h2>{d.name}</h2>
        <div class="muted small">{label(d.category)}</div>
      </div>
    </div>
    <p class="why small muted">
      {#if d.category === 'unknown'}Scavenger couldn't tell what this is yet.
      {:else}Identified because {d.category_reason}.{/if}
    </p>
    <dl>
      {#if d.addresses.length}<dt>Address</dt><dd class="mono">{d.addresses.join(', ')}</dd>{/if}
      {#if d.macs.length}<dt>Hardware address</dt><dd class="mono">{d.macs.join(', ')}</dd>{/if}
      {#if d.names.length}<dt>Names</dt><dd>{d.names.join(', ')}</dd>{/if}
      <dt>Open ports</dt><dd>{d.ports.length ? d.ports.join(', ') : 'None found'}</dd>
      {#if d.services.length}<dt>Advertises</dt><dd>{d.services.join(', ')}</dd>{/if}
      <dt>Status</dt>
      <dd>{d.presence === 'present' ? 'On the network' : d.presence === 'stale' ? 'Not seen lately' : d.presence === 'absent' ? 'Gone' : 'Unknown'}
        {#if d.last_seen}<span class="muted"> · seen {ago(d.last_seen)}</span>{/if}</dd>
      {#if d.first_seen}<dt>First seen</dt><dd>{new Date(d.first_seen).toLocaleString()}</dd>{/if}
      <dt>Learned from</dt><dd>{d.sources.map((s) => SOURCES[s] ?? s).join(', ')}</dd>
    </dl>
  {/if}
</aside>

<style>
  .inspector { height: 100%; overflow-y: auto; }
  .top { margin: -8px 0 8px -12px; }
  .back { padding-left: 12px; }
  .head { gap: 12px; }
  .head svg { width: 32px; height: 32px; fill: none; stroke: var(--accent); stroke-width: 1.5; stroke-linecap: round;
              stroke-linejoin: round; flex: none; }
  .why { margin: 12px 0 16px; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 8px 16px; margin: 0; }
  dt { font-size: 12px; color: var(--text-2); }
  dd { margin: 0; word-break: break-word; }
</style>
