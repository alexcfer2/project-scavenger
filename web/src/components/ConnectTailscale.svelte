<script>
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  let { onclose, onchange, onopen } = $props();

  let st = $state(null);
  let clientId = $state('');
  let secret = $state('');
  let busy = $state(false);
  let error = $state('');

  async function load() { st = await api('/integrations/tailscale'); }
  $effect(() => { load().catch((e) => (error = e.message)); });

  async function run(fn) {
    busy = true;
    error = '';
    try {
      st = await fn();
      secret = '';
      onchange?.();
    } catch (e) {
      error = e.message;
      if (st?.connected) await load().catch(() => {});
    }
    busy = false;
  }
  const connect = (e) => {
    e.preventDefault();
    run(() => api('/integrations/tailscale', { method: 'POST', body: { client_id: clientId, secret } }));
  };
  const recheck = () => run(() => api('/integrations/tailscale/check', { method: 'POST' }));
  const disconnect = () => run(() => api('/integrations/tailscale', { method: 'DELETE' }));
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Connect Tailscale</h2>
  <p class="muted small">
    See the devices that reach your network from elsewhere, and which of your devices at home are on Tailscale.
    Scavenger only reads the list. Unlike the other connections, it contacts Tailscale over the internet to get it.
  </p>

  {#if !st}
    <p class={error ? 'error' : 'muted'}>{error || 'Loading…'}</p>
  {:else if st.connected}
    <div class="ok">✓ Connected to Tailscale</div>
    <p>{st.remote} remote, {st.at_home} at home{st.synced_at ? ` · updated ${ago(st.synced_at)}` : ''}</p>
    {#each st.reach as r (r.name)}
      <p class="small muted">Remote devices can reach <b>{r.networks.join(', ')}</b> through {r.name}, unless your
        Tailscale access rules say otherwise.</p>
    {/each}
    {#each st.expiring as e (e.name)}
      <p class="warn small">{e.name}'s Tailscale login {e.days ? `runs out in ${e.days} ${e.days === 1 ? 'day' : 'days'}` : 'has run out or runs out today'}.</p>
    {/each}
    {#if st.to_confirm.length}
      <h3>Is this the same device?</h3>
      {#each st.to_confirm as d (d.id)}
        <button class="ghost left" onclick={() => onopen?.(d.id)}>{d.name} ›</button>
      {/each}
    {/if}
    {#if error || st.error}<p class="error small">{error || st.error}</p>{/if}
    <div><button class="check" onclick={recheck} disabled={busy}>{busy ? 'Checking…' : 'Check again'}</button></div>
    <button class="danger ghost left" onclick={disconnect} disabled={busy}>Disconnect and forget the credential</button>
  {:else}
    <details>
      <summary>How to create a read-only credential (2 minutes)</summary>
      <ol class="small">
        <li>In Tailscale's admin console, open <b>Settings → Trust credentials → Credential</b> and choose <b>OAuth</b>.</li>
        <li>Under <b>Devices</b>, tick <b>Read</b> for <b>Core</b>, and nothing else. Scavenger refuses a credential that can change things.</li>
        <li>Copy the client ID and the secret. The secret is shown once.</li>
      </ol>
    </details>
    <form class="stack" onsubmit={connect}>
      <div>
        <label for="tid">Client ID</label>
        <input id="tid" bind:value={clientId} autocomplete="off" spellcheck="false" />
      </div>
      <div>
        <label for="tsec">Secret</label>
        <input id="tsec" type="password" bind:value={secret} autocomplete="off" />
      </div>
      {#if error}<p class="error">{error}</p>{/if}
      <button class="primary" disabled={busy || !clientId.trim() || !secret.trim()}>{busy ? 'Connecting…' : 'Connect'}</button>
      <p class="small faint">The credential is stored encrypted on this Scavenger only, and sent only to Tailscale.</p>
    </form>
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h2 { margin-bottom: 6px; }
  h3 { margin: var(--s4) 0 var(--s2); }
  details { margin: var(--s4) 0; }
  summary { cursor: pointer; color: var(--accent); font-weight: 600; }
  ol { padding-left: 18px; margin: 8px 0 0; }
  ol li { margin-bottom: 6px; }
  .left { padding-left: 0; display: block; text-align: left; }
  .check { margin: var(--s4) 0 var(--s2); }
  button.primary { width: 100%; padding: 10px; }
  .warn { color: var(--warn); font-weight: 600; }
  .ok { color: var(--positive); font-weight: 600; margin-top: var(--s4); }
</style>
