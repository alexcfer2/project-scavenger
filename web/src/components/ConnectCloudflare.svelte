<script>
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  import { state as doorState, working } from '../lib/doors.js';
  import DevicePicker from './DevicePicker.svelte';
  let { nodes, onclose, onchange, onopen } = $props();

  let st = $state(null);
  let token = $state('');
  let account = $state('');
  let askAccount = $state(false);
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
      if (e.status === 409) askAccount = true; // a narrow token may not be able to say which account it's for
      if (st?.connected) await load().catch(() => {});
    }
    busy = false;
  }
  const connect = (e) => { e.preventDefault(); run(() => api('/integrations/cloudflare', { method: 'POST', body: { token, account } })); };
  const recheck = () => run(() => api('/integrations/cloudflare/check', { method: 'POST' }));
  const disconnect = () => run(() => api('/integrations/cloudflare', { method: 'DELETE' }));
  const machine = (t, slot, id) => run(() => api(`/tunnels/${t}/machine`, { method: 'POST', body: { entity_id: id, slot } }));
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
        <div class="small muted lbl">{t.slots.length > 1 ? `It runs on ${t.slots.length} machines. Which ones?` : 'Which machine runs it?'}</div>
        {#each t.slots as x, i (i)}
          <div class="pick"><DevicePicker {nodes} value={x.answered ? x.id : undefined} disabled={busy} onpick={(id) => machine(t.id, i, id)} label={`Machine ${i + 1} running ${t.name}`} /></div>
        {/each}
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
        <li>In the Cloudflare dashboard, click the person icon, then <b>Settings → API credentials → API tokens → + Create token</b>.</li>
        <li>Choose <b>Start from scratch</b>, then <b>Start with an Account policy</b>. Next to <b>Include</b>, pick the account that holds your tunnels.</li>
        <li>Search for <code>tunnel</code> and tick <b>Read</b> on <b>Cloudflare Tunnel</b>. Then search for <code>Access: Apps</code> and tick <b>Read</b> on <b>Access: Apps and Policies</b>.</li>
        <li><b>Continue to summary</b>, then <b>Create Token</b>. Copy it: it's shown once.</li>
      </ol>
      <p class="small"><a href="https://github.com/alexcfer2/project-scavenger/blob/main/docs/guides/CLOUDFLARE.md" target="_blank" rel="noopener noreferrer">Full guide ↗</a></p>
      <p class="small warn">Choose Read, not Edit. Cloudflare doesn't let Scavenger check this for you.</p>
    </details>
    <form class="stack" onsubmit={connect}>
      <div>
        <label for="cft">API token</label>
        <input id="cft" type="password" bind:value={token} autocomplete="off" />
      </div>
      {#if askAccount}
        <div>
          <label for="cfa">Account ID</label>
          <input id="cfa" bind:value={account} autocomplete="off" spellcheck="false" />
          <p class="small muted">Open your Cloudflare dashboard and copy the page's whole address: the ID is in it, right after <code>dash.cloudflare.com/</code>.</p>
        </div>
      {/if}
      {#if error}<p class="error">{error}</p>{/if}
      <button class="primary" disabled={busy || !token.trim() || (askAccount && !account.trim())}>{busy ? 'Connecting…' : 'Connect'}</button>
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
  code { font-family: var(--mono); font-size: 12px; background: var(--sidebar); padding: 1px 5px; border-radius: 4px; }
  .tunnel { border: 1px solid var(--line); border-radius: var(--r); padding: 10px 12px; margin-bottom: 8px; }
  .pick + .pick { margin-top: 6px; }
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
