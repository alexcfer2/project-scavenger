<script>
  import { untrack } from 'svelte';
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  let { nodes, device = null, onclose, onchange, onopen } = $props();

  let st = $state(null);
  let picked = $state(untrack(() => device) ?? '');
  let user = $state('scavenger');
  let auth = $state('');
  let privacy = $state('');
  let busy = $state(false);
  let error = $state('');

  const done = $derived(new Set(st?.hosts.filter((h) => !h.error).map((h) => h.device?.id)));
  const boxes = $derived(nodes.filter((n) => ['nas', 'server'].includes(n.category) && !n.host && n.presence !== 'absent' && !done.has(n.id))
    .sort((a, b) => (b.category === 'nas') - (a.category === 'nas') || a.name.localeCompare(b.name, undefined, { numeric: true })));

  async function load() { st = await api('/integrations/nas'); }
  $effect(() => { load().catch((e) => (error = e.message)); });
  $effect(() => { if (st && !untrack(() => picked) && boxes.filter((n) => n.category === 'nas').length === 1) picked = boxes[0].id; });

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
  async function connect(e) {
    e.preventDefault();
    if (await run(() => api('/integrations/nas', { method: 'POST', body: { entity_id: picked, user, auth, privacy } }))) {
      auth = '';
      privacy = '';
      picked = '';
    }
  }
  const recheck = () => run(() => api('/integrations/nas/check', { method: 'POST' }));
  const forget = (id) => run(() => api(`/integrations/nas/${id}`, { method: 'DELETE' }));
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Connect your NAS</h2>
  <p class="muted small">See its model, how full it is, whether its disks are healthy, and the speed of its network ports.</p>

  {#if !st}
    <p class={error ? 'error' : 'muted'}>{error || 'Loading…'}</p>
  {:else}
    {#each st.hosts as h (h.id)}
      <div class="host">
        <div class="row"><b class="grow">{h.device?.name ?? 'Unknown NAS'}</b>{#if !h.error}<span class="small ok">✓ Connected</span>{/if}</div>
        {#if h.model}<div class="small muted">{h.model}</div>{/if}
        {#if h.error}<p class="small warn">{h.error}</p>{/if}
        <div class="small muted">{h.checked_at ? `Updated ${ago(h.checked_at)}` : ''}</div>
        <div class="row small">
          {#if h.device}<button class="ghost left" onclick={() => onopen(h.device.id)}>See it ›</button>{/if}
          <button class="ghost danger left" disabled={busy} onclick={() => forget(h.id)}>Disconnect</button>
        </div>
      </div>
    {/each}
    {#if st.hosts.length}<button onclick={recheck} disabled={busy}>{busy ? 'Checking…' : 'Check again'}</button>{/if}

    {#if boxes.length}
      <h3>{st.hosts.length ? 'Add another' : '1. On your Synology'}</h3>
      <ol class="small">
        <li>Open <b>Control Panel → Terminal &amp; SNMP → SNMP</b>.</li>
        <li>Tick <b>Enable SNMP service</b>, then <b>SNMPv3</b>. Leave <b>SNMPv1, SNMPv2c</b> unticked: those aren't encrypted.</li>
        <li>Username: <b>scavenger</b>. Protocol: <b>SHA</b>, with a new password.</li>
        <li>Tick <b>Enable SNMP privacy</b>. Protocol: <b>AES</b>, with another new password.</li>
        <li>Press <b>Apply</b>. If the Synology's firewall is on, allow SNMP from Scavenger.</li>
      </ol>
      <p class="small muted">Make up both passwords: don't reuse your Synology login. They only allow reading.</p>
      <h3>2. Here</h3>
      <form class="stack" onsubmit={connect}>
        <div><label for="nd">NAS</label><select id="nd" bind:value={picked}><option value="">Choose…</option>{#each boxes as n (n.id)}<option value={n.id}>{n.name}</option>{/each}</select></div>
        <div><label for="nu">Username</label><input id="nu" bind:value={user} autocomplete="off" spellcheck="false" maxlength="32" /></div>
        <div><label for="na">Password (SHA)</label><input id="na" type="password" bind:value={auth} autocomplete="new-password" /></div>
        <div><label for="np">Privacy password (AES)</label><input id="np" type="password" bind:value={privacy} autocomplete="new-password" /></div>
        {#if error}<p class="error">{error}</p>{/if}
        <button class="primary" disabled={busy || !picked || !user.trim() || auth.length < 8 || privacy.length < 8}>{busy ? 'Connecting…' : 'Connect'}</button>
        <p class="small faint">At least 8 characters each. Stored encrypted on this Scavenger only.</p>
      </form>
    {:else if error}<p class="error">{error}</p>{/if}
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h2 { margin-bottom: 6px; }
  h3 { margin: var(--s5) 0 var(--s2); }
  ol { padding-left: 18px; margin: 8px 0; }
  ol li { margin-bottom: 6px; }
  .host { border: 1px solid var(--line); border-radius: var(--r); padding: 12px 14px; margin-bottom: 8px; }
  .host p { margin: 4px 0; }
  .left { padding-left: 0; }
  button.primary { width: 100%; padding: 10px; }
  .ok { color: var(--positive); font-weight: 600; }
  .warn { color: var(--warn); font-weight: 600; }
</style>
