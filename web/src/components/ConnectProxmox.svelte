<script>
  import { api } from '../lib/api.js';
  let { onclose, onchange } = $props();

  let st = $state(null);
  let adding = $state(false);
  let url = $state('');
  let tokenId = $state('');
  let secret = $state('');
  let busy = $state(false);
  let error = $state('');

  async function load() {
    st = await api('/integrations/proxmox');
    adding = !st.hosts.length;
    if (adding && !url) url = st.suggested[0]?.url ?? '';
  }
  $effect(() => { load().catch((e) => (error = e.message)); });

  async function run(fn) {
    busy = true;
    error = '';
    try {
      st = await fn();
      onchange?.();
      setTimeout(() => onchange?.(), 15000); // the scan it started brings the VMs and containers in
      return true;
    } catch (e) {
      error = e.message;
      return false;
    } finally { busy = false; }
  }
  function add(to = '') {
    url = to;
    tokenId = '';
    secret = '';
    error = '';
    adding = true;
  }
  async function connect(e) {
    e.preventDefault();
    if (await run(() => api('/integrations/proxmox', { method: 'POST', body: { url, token_id: tokenId, secret } }))) {
      secret = '';
      adding = false;
    }
  }
  const recheck = (id) => run(() => api(`/integrations/proxmox/${id}/check`, { method: 'POST' }));
  const forget = (id) => run(() => api(`/integrations/proxmox/${id}`, { method: 'DELETE' }));
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Connect Proxmox</h2>
  <p class="muted small">
    With a read-only token, Scavenger shows which VMs and containers run on which host, including ones that are
    stopped. It never starts, stops or changes anything.
  </p>

  {#if !st}
    <p class="muted">Loading…</p>
  {:else}
    {#each st.hosts as h (h.id)}
      <div class="host">
        <div class="row"><b class="grow">{h.nodes.join(', ') || h.url}</b>{#if !h.error}<span class="ok small">✓ Connected</span>{/if}</div>
        <div class="small muted mono">{h.url}</div>
        {#if h.error}<p class="error small">{h.error}</p>{:else}<div class="small muted">{h.guests} VMs and containers ({h.running} running)</div>{/if}
        {#if h.fingerprint}<div class="small faint">Certificate pinned · {h.fingerprint.split(':').slice(0, 6).join(':')}…</div>{/if}
        <div class="row small acts"><button class="ghost left" onclick={() => recheck(h.id)} disabled={busy}>Check again</button><button class="ghost danger left" onclick={() => forget(h.id)} disabled={busy}>Disconnect</button></div>
      </div>
    {/each}
    {#if !adding}
      {#if error}<p class="error">{error}</p>{/if}
      {#each st.suggested as x (x.url)}<button class="wide" onclick={() => add(x.url)}>Connect {x.name}</button>{/each}
      <button class="wide" onclick={() => add()}>Connect another Proxmox</button>
      <p class="small faint">In a cluster? Connecting one of its servers brings in all of them.</p>
    {/if}
  {/if}
  {#if st && adding}
    {#if st.hosts.length}<h3>Another Proxmox</h3>{/if}
    <details>
      <summary>How to create a read-only token (2 minutes)</summary>
      <ol class="small">
        <li>Datacenter → <b>Permissions → API Tokens → Add</b>. Pick a user (one only for Scavenger is best) and a token name, keep “Privilege Separation” ticked. Copy the secret: it's shown once.</li>
        <li>Datacenter → <b>Permissions → Add</b>, path <code>/</code>, role <b>PVEAuditor</b>, for the <i>user</i> and again for the <i>token</i>.</li>
        <li>Make sure this Scavenger can reach Proxmox on port 8006.</li>
      </ol>
    </details>
    <form class="stack" onsubmit={connect}>
      <div>
        <label for="purl">Proxmox address</label>
        <input id="purl" bind:value={url} placeholder="https://proxmox.lan:8006" autocomplete="off" spellcheck="false" />
      </div>
      <div>
        <label for="ptok">Token ID</label>
        <input id="ptok" bind:value={tokenId} placeholder="user@realm!tokenname" autocomplete="off" spellcheck="false" />
      </div>
      <div>
        <label for="psec">Secret</label>
        <input id="psec" type="password" bind:value={secret} autocomplete="off" />
      </div>
      {#if error}<p class="error">{error}</p>{/if}
      <button class="primary" disabled={busy || !url || !tokenId || !secret}>{busy ? 'Connecting…' : 'Connect'}</button>
      {#if st.hosts.length}<button type="button" class="ghost" onclick={() => { adding = false; error = ''; }}>Cancel</button>{/if}
      <p class="small faint">Each Proxmox needs its own token, except that a cluster shares one. It's stored encrypted on this Scavenger only, and sent only to that Proxmox.</p>
    </form>
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h2 { margin-bottom: 6px; }
  details { margin: var(--s4) 0; }
  summary { cursor: pointer; color: var(--accent); font-weight: 600; }
  ol { padding-left: 18px; margin: 8px 0 0; }
  ol li { margin-bottom: 6px; }
  code { font-family: var(--mono); font-size: 12px; background: var(--sidebar); padding: 1px 5px; border-radius: 4px; }
  .left { padding-left: 0; }
  .host { border: 1px solid var(--line); border-radius: var(--r); padding: 12px 14px; margin: 10px 0; }
  .host p { margin: 4px 0; }
  .wide { width: 100%; padding: 10px; margin-top: 8px; }
  h3 { margin: var(--s4) 0 0; }
  button.primary { width: 100%; padding: 10px; }
  .ok { color: var(--positive); font-weight: 600; }
</style>
