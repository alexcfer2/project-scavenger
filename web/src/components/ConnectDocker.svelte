<script>
  import { untrack } from 'svelte';
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  let { nodes, device = null, onclose, onchange, onopen } = $props();

  let st = $state(null);
  let picked = $state(untrack(() => device) ?? '');
  let setup = $state(null);
  let busy = $state(false);
  let error = $state('');
  let copied = $state(false);

  const KINDS = ['server', 'nas', 'computer', 'hypervisor'];
  const done = $derived(new Set(st?.hosts.map((h) => h.device?.id)));
  const machines = $derived(nodes.filter((n) => KINDS.includes(n.category) && n.presence !== 'absent' && !done.has(n.id))
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })));

  async function load() { st = await api('/integrations/docker'); }
  $effect(() => { load().catch((e) => (error = e.message)); });
  $effect(() => { // the command is for this machine
    const id = picked;
    setup = null;
    error = '';
    if (id) api(`/integrations/docker/setup/${id}`).then((r) => { if (picked === id) setup = r; }, (e) => { if (picked === id) error = e.message; });
  });

  async function run(fn) {
    busy = true;
    error = '';
    try {
      st = await fn();
      onchange?.();
      return true;
    } catch (e) {
      error = e.message;
      return false;
    } finally { busy = false; }
  }
  async function connect() {
    if (await run(() => api('/integrations/docker', { method: 'POST', body: { entity_id: picked } }))) picked = '';
  }
  const recheck = () => run(() => api('/integrations/docker/check', { method: 'POST' }));
  const forget = (id) => run(() => api(`/integrations/docker/${id}`, { method: 'DELETE' }));
  async function copy() { // clipboard needs https; plain http gets the old way
    try { await navigator.clipboard.writeText(setup.command); } catch {
      document.querySelector('#dcmd').select();
      document.execCommand('copy');
    }
    copied = true;
    setTimeout(() => (copied = false), 2000);
  }
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Connect Docker</h2>
  <p class="muted small">See the apps on each machine, and which one a public address leads to.</p>

  {#if !st}
    <p class={error ? 'error' : 'muted'}>{error || 'Loading…'}</p>
  {:else}
    {#each st.hosts as h (h.id)}
      <div class="host">
        <div class="row"><b class="grow">{h.device?.name ?? 'Unknown machine'}</b><span class="small" class:ok={!h.error}>{h.error ? '' : `✓ ${h.apps} ${h.apps === 1 ? 'app' : 'apps'}`}</span></div>
        {#if h.error}<p class="small warn">{h.error}</p>{/if}
        <div class="small muted">{h.checked_at ? `Updated ${ago(h.checked_at)}` : ''}</div>
        <div class="row small">
          {#if h.device}<button class="ghost left" onclick={() => onopen(h.device.id)}>See apps ›</button>{/if}
          <button class="ghost danger left" disabled={busy} onclick={() => forget(h.id)}>Disconnect</button>
        </div>
      </div>
    {/each}
    {#if st.hosts.length}
      <button onclick={recheck} disabled={busy}>Check again</button>
      <p class="small faint">After disconnecting, remove the helper too: <code>docker rm -f scavenger-docker</code></p>
    {/if}

    <h3>{st.hosts.length ? 'Add another machine' : '1. Which machine runs Docker?'}</h3>
    <select bind:value={picked} aria-label="Machine running Docker">
      <option value="">Choose…</option>
      {#each machines as n (n.id)}<option value={n.id}>{n.name}</option>{/each}
    </select>
    {#if error}<p class="error">{error}</p>{/if}
    {#if setup}
      <h3>2. Give Scavenger a fixed address</h3>
      <p class="small muted">In your router's DHCP settings, reserve <b>{setup.scavenger}</b> for Scavenger. The next step trusts only that address, so if it changes, this stops working. Skip this if it's fixed already.</p>
      <h3>3. Run this on {machines.find((n) => n.id === picked)?.name ?? 'it'}</h3>
      <textarea id="dcmd" readonly rows="7" onclick={(e) => e.currentTarget.select()}>{setup.command}</textarea>
      <button onclick={copy}>{copied ? '✓ Copied' : 'Copy'}</button>
      <details>
        <summary>Is this safe?</summary>
        <p class="small muted">It starts a small open-source helper, <a href="https://github.com/wollomatic/socket-proxy" target="_blank" rel="noreferrer">socket-proxy</a>.
          The helper itself can use Docker, so it's as trusted as Docker is, but it's locked to passing on two things: Docker's version and the list of running apps.
          It can't start, stop or change anything for others, or show an app's passwords, and it only answers Scavenger's address ({setup.scavenger}).
          The list isn't encrypted on its way across your network.</p>
      </details>
      <h3>4. Connect</h3>
      <button class="primary" onclick={connect} disabled={busy}>{busy ? 'Connecting…' : 'Connect'}</button>
    {/if}
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h2 { margin-bottom: 6px; }
  h3 { margin: var(--s5) 0 var(--s2); }
  .host { border: 1px solid var(--line); border-radius: var(--r); padding: 12px 14px; margin-bottom: 8px; }
  .host p { margin: 4px 0; }
  .left { padding-left: 0; }
  textarea { font-family: var(--mono); font-size: 12px; resize: vertical; margin-bottom: 6px; }
  details { margin: var(--s3) 0; }
  summary { cursor: pointer; color: var(--accent); font-weight: 600; }
  button.primary { width: 100%; padding: 10px; }
  .ok { color: var(--positive); font-weight: 600; }
  .warn { color: var(--warn); font-weight: 600; }
</style>
