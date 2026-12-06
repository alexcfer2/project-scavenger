<script>
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  import { state as doorState, working } from '../lib/doors.js';
  import DevicePicker from './DevicePicker.svelte';
  let { nodes, onclose, onchange, onopen } = $props();

  let st = $state(null);
  let token = $state('');
  let busy = $state(false);
  let error = $state('');

  async function load() { st = await api('/integrations/cloudflare'); }
  $effect(() => { load().catch((e) => (error = e.message)); });

  async function run(fn) {
    busy = true;
    error = '';
    try {
      st = await fn();
      token = '';
      onchange?.();
    } catch (e) {
      error = e.message;
      if (st?.connected) await load().catch(() => {});
    }
    busy = false;
  }
  const connect = (e) => { e.preventDefault(); run(() => api('/integrations/cloudflare', { method: 'POST', body: { token } })); };
  const recheck = () => run(() => api('/integrations/cloudflare/check', { method: 'POST' }));
  const disconnect = () => run(() => api('/integrations/cloudflare', { method: 'DELETE' }));
  const machine = (t, id) => run(() => api(`/tunnels/${t}/machine`, { method: 'POST', body: { entity_id: id } }));
  const STATUS = { healthy: 'Up', degraded: 'Up, with problems', down: 'Down', inactive: 'Not running' };
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Connect Cloudflare</h2>
  <p class="muted small">
    See what your Cloudflare Tunnels make public, where each address leads, and whether it asks for a login first.
    Scavenger only reads. It contacts Cloudflare over the internet to do so.
  </p>

  {#if !st}
    <p class={error ? 'error' : 'muted'}>{error || 'Loading…'}</p>
  {:else if st.connected}
    <div class="ok">✓ Connected to Cloudflare</div>
    <p class="small muted">{st.doors.length} public {st.doors.length === 1 ? 'address' : 'addresses'}{st.synced_at ? ` · updated ${ago(st.synced_at)}` : ''}</p>
    {#if !st.knows_logins}<p class="warn small">The token can't read Cloudflare Access, so Scavenger can't tell which addresses ask for a login. Add Access: Apps and Policies &gt; Read.</p>{/if}
    {#if st.needs_dns}<p class="warn small">At least one tunnel is set up in a file. To see its addresses, add Zone &gt; Zone &gt; Read and Zone &gt; DNS &gt; Read to the token.</p>{/if}
    <h3>Tunnels</h3>
    {#each st.tunnels as t (t.id)}
      <div class="tunnel">
        <div class="row"><b class="grow">{t.name}</b><span class="small" class:warn={t.status === 'down' || t.status === 'degraded'}>{STATUS[t.status] ?? t.status}</span></div>
        <div class="small muted lbl">Which machine runs it?</div>
        <DevicePicker {nodes} value={t.answered ? t.machine?.id ?? null : undefined} disabled={busy} onpick={(id) => machine(t.id, id)} label={`Machine running ${t.name}`} />
        {#if t.networks.length}<p class="small muted">Also lets your Cloudflare users reach {t.networks.join(', ')}.</p>{/if}
      </div>
    {:else}<p class="muted">No tunnels.</p>{/each}
    {#if st.doors.length}
      <h3>Public addresses</h3>
      {#each st.doors as d (d.id)}
        <button class="ghost door" onclick={() => onopen(d.id)}>
          <span>{d.label} ›</span>
          <span class="small" class:warn={!working(d) || d.protection === 'open' || d.protection === 'partly'}>{doorState(d)}</span>
        </button>
      {/each}
    {/if}
    {#if error || st.error}<p class="error small">{error || st.error}</p>{/if}
    <div><button class="check" onclick={recheck} disabled={busy}>{busy ? 'Checking…' : 'Check again'}</button></div>
    <button class="danger ghost left" onclick={disconnect} disabled={busy}>Disconnect and forget the token</button>
  {:else}
    <details>
      <summary>How to create a read-only token (2 minutes)</summary>
      <ol class="small">
        <li>In the Cloudflare dashboard: <b>My Profile → API Tokens → Create Token → Create Custom Token</b>.</li>
        <li>Add two permissions, both <b>Read</b>: <b>Account · Cloudflare Tunnel</b> and <b>Account · Access: Apps and Policies</b>.</li>
        <li>Create it and copy the token. It's shown once.</li>
      </ol>
      <p class="small warn">Choose Read, not Edit. Cloudflare doesn't let Scavenger check this for you.</p>
    </details>
    <form class="stack" onsubmit={connect}>
      <div>
        <label for="cft">API token</label>
        <input id="cft" type="password" bind:value={token} autocomplete="off" />
      </div>
      {#if error}<p class="error">{error}</p>{/if}
      <button class="primary" disabled={busy || !token.trim()}>{busy ? 'Connecting…' : 'Connect'}</button>
      <p class="small faint">The token is stored encrypted on this Scavenger only, and sent only to Cloudflare.</p>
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
  .tunnel { border: 1px solid var(--line); border-radius: var(--r); padding: 10px 12px; margin-bottom: 8px; }
  .lbl { margin: 6px 0 4px; }
  .door { display: flex; flex-direction: column; align-items: flex-start; text-align: left; padding: 6px 0; width: 100%;
          overflow-wrap: anywhere; }
  .door .small { color: var(--text-2); }
  .warn, .door .warn { color: var(--warn); }
  .left { padding-left: 0; display: block; }
  .check { margin: var(--s4) 0 var(--s2); }
  button.primary { width: 100%; padding: 10px; }
  .ok { color: var(--positive); font-weight: 600; margin-top: var(--s4); }
</style>
