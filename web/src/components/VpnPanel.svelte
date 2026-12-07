<script>
  // A device that can connect over WireGuard.
  import { untrack } from 'svelte';
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  import DevicePicker from './DevicePicker.svelte';
  let { peer, nodes, onclose, onopen, onchange } = $props();
  let name = $state(untrack(() => peer.name));
  let busy = $state(false);
  let error = $state('');

  async function save(home) {
    busy = true;
    error = '';
    const [, host, id] = peer.id.split(':');
    try {
      await api(`/integrations/wireguard/${host}/peers/${id}`, { method: 'POST', body: { name: name.trim(), home } });
      await onchange?.();
    } catch (e) { error = e.message; }
    busy = false;
  }
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>{peer.name}</h2>
  <p class="muted small">Can connect over WireGuard{peer.machine ? ` through ${peer.machine.name}` : ''}</p>
  <dl>
    <dt>Status</dt><dd>{peer.online ? 'Connected when last checked' : peer.last_seen ? `Last connected ${ago(peer.last_seen)}` : 'Never connected'}</dd>
    {#if peer.address}<dt>VPN address</dt><dd class="mono">{peer.address}</dd>{/if}
    {#if peer.routes.length}<dt>Also brings</dt><dd class="mono">{peer.routes.join(', ')}</dd>{/if}
  </dl>
  <form onsubmit={(e) => { e.preventDefault(); save(peer.home?.id ?? null); }}>
    <label for="vn">Name</label>
    <div class="row"><input id="vn" bind:value={name} maxlength="60" /><button disabled={busy || name.trim() === peer.name}>Save</button></div>
  </form>
  <label class="gap" for="vh">Is it one of your devices at home?</label>
  <DevicePicker {nodes} value={peer.home?.id ?? null} none="No" disabled={busy} onpick={(id) => save(id)} label="The same device at home" />
  {#if peer.home}<button class="ghost left" onclick={() => onopen(peer.home.id)}>See {peer.home.name} ›</button>{/if}
  {#if error}<p class="error">{error}</p>{/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  dl { display: grid; grid-template-columns: auto 1fr; gap: 6px 16px; margin: var(--s4) 0; }
  dt { color: var(--text-2); }
  dd { margin: 0; overflow-wrap: anywhere; }
  .gap { margin-top: var(--s4); }
  .left { padding-left: 0; }
</style>
