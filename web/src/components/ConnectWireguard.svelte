<script>
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  let { nodes, onclose, onchange } = $props();

  let st = $state(null);
  let picked = $state('');
  let source = $state('wgeasy');
  let password = $state('');
  let setup = $state(null);
  let busy = $state(false);
  let error = $state('');
  let copied = $state(false);

  const machines = $derived(nodes.filter((n) => ['server', 'nas', 'computer', 'hypervisor', 'router'].includes(n.category) && n.presence !== 'absent')
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })));

  async function load() { st = await api('/integrations/wireguard'); }
  $effect(() => { load().catch((e) => (error = e.message)); });
  $effect(() => {
    const id = picked;
    setup = null;
    error = '';
    if (id && source === 'exporter') api(`/integrations/wireguard/setup/${id}`).then((r) => { if (picked === id) setup = r; }, (e) => { if (picked === id) error = e.message; });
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
    if (await run(() => api('/integrations/wireguard', { method: 'POST', body: { entity_id: picked, source, password: source === 'wgeasy' ? password : '' } }))) {
      password = '';
      picked = '';
    }
  }
  const recheck = () => run(() => api('/integrations/wireguard/check', { method: 'POST' }));
  const forget = (id) => run(() => api(`/integrations/wireguard/${id}`, { method: 'DELETE' }));
  async function copy() {
    try { await navigator.clipboard.writeText(setup.command); } catch {
      document.querySelector('#wcmd').select();
      document.execCommand('copy');
    }
    copied = true;
    setTimeout(() => (copied = false), 2000);
  }
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Connect WireGuard</h2>
  <p class="muted small">See who has a key to your network, and who hasn't used theirs in a long time.</p>

  {#if !st}
    <p class={error ? 'error' : 'muted'}>{error || 'Loading…'}</p>
  {:else}
    {#each st.hosts as h (h.id)}
      <div class="host">
        <div class="row"><b class="grow">{h.machine?.name ?? 'Unknown machine'}</b>{#if !h.error}<span class="small ok">✓ {h.peers} {h.peers === 1 ? 'device' : 'devices'}</span>{/if}</div>
        {#if h.error}<p class="small warn">{h.error}</p>{/if}
        <div class="small muted">{h.checked_at ? `Updated ${ago(h.checked_at)}` : ''}</div>
        <button class="ghost danger left small" disabled={busy} onclick={() => forget(h.id)}>Disconnect</button>
      </div>
    {/each}
    {#if st.hosts.length}<button onclick={recheck} disabled={busy}>{busy ? 'Checking…' : 'Check again'}</button>{/if}

    <h3>{st.hosts.length ? 'Add another' : 'How do you run WireGuard?'}</h3>
    <div class="segmented">
      <button class:on={source === 'wgeasy'} onclick={() => (source = 'wgeasy')}>wg-easy</button>
      <button class:on={source === 'exporter'} onclick={() => (source = 'exporter')}>Linux</button>
    </div>
    <p class="small muted">On a router? Not supported yet. OPNsense, for one, can't show WireGuard's status without also allowing changes.</p>
    <label class="gap" for="wm">Which machine is it on?</label>
    <select id="wm" bind:value={picked}><option value="">Choose…</option>{#each machines as n (n.id)}<option value={n.id}>{n.name}</option>{/each}</select>

    {#if picked && source === 'wgeasy'}
      <ol class="small">
        <li>In wg-easy (version 15 or later), open <b>Admin Panel → General</b>.</li>
        <li>Switch on <b>Prometheus</b>, and set a password for it. Make up a new one.</li>
        <li>wg-easy's page must be reachable on port 51821 without HTTPS.</li>
      </ol>
      <label for="wp">That password</label>
      <input id="wp" type="password" bind:value={password} autocomplete="new-password" />
      <p class="small faint">Stored encrypted here. It only shows status, but crosses your network unencrypted.</p>
    {:else if setup}
      <p class="small">Run this on it. It needs Docker, and WireGuard running on the machine itself rather than in a container.</p>
      <textarea id="wcmd" readonly rows="6" onclick={(e) => e.currentTarget.select()}>{setup.command}</textarea>
      <button onclick={copy}>{copied ? '✓ Copied' : 'Copy'}</button>
      <details>
        <summary>Is this safe?</summary>
        <p class="small muted">It starts a small open-source helper, <a href="https://github.com/MindFlavor/prometheus_wireguard_exporter" target="_blank" rel="noreferrer">prometheus_wireguard_exporter</a>,
          which publishes WireGuard's status. To read that it needs the right to manage networking, so it's trusted with that machine's network.
          It has no password: anyone on your home network can see the list of devices, their VPN addresses, public keys and when they connected. It doesn't show private keys.</p>
      </details>
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
    {#if picked && (source === 'wgeasy' || setup)}<button class="primary" onclick={connect} disabled={busy}>{busy ? 'Connecting…' : 'Connect'}</button>{/if}
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h2 { margin-bottom: 6px; }
  h3 { margin: var(--s5) 0 var(--s2); }
  ol { padding-left: 18px; margin: 12px 0; }
  ol li { margin-bottom: 6px; }
  .host { border: 1px solid var(--line); border-radius: var(--r); padding: 12px 14px; margin-bottom: 8px; }
  .host p { margin: 4px 0; }
  .left { padding-left: 0; }
  .gap { margin-top: var(--s3); }
  textarea { font-family: var(--mono); font-size: 12px; resize: vertical; margin-bottom: 6px; }
  details { margin: var(--s3) 0; }
  summary { cursor: pointer; color: var(--accent); font-weight: 600; }
  button.primary { width: 100%; padding: 10px; margin-top: var(--s3); }
  .ok { color: var(--positive); font-weight: 600; }
  .warn { color: var(--warn); font-weight: 600; }
</style>
