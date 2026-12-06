<script>
  import { api } from '../lib/api.js';
  let { onclose, onchange } = $props();

  let st = $state(null);
  let url = $state('');
  let tokenId = $state('');
  let secret = $state('');
  let busy = $state(false);
  let error = $state('');

  async function load() {
    st = await api('/integrations/proxmox');
    if (!url) url = st.url ?? st.suggested_url ?? '';
  }
  $effect(() => { load().catch((e) => (error = e.message)); });

  async function connect(e) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      st = await api('/integrations/proxmox', { method: 'POST', body: { url, token_id: tokenId, secret } });
      secret = '';
      onchange?.();
      setTimeout(() => onchange?.(), 15000); // the scan it started brings the VMs and containers in
    } catch (err) {
      error = err.message;
    }
    busy = false;
  }

  async function recheck() {
    busy = true;
    error = '';
    try {
      st = await api('/integrations/proxmox/check', { method: 'POST' });
      onchange?.();
      setTimeout(() => onchange?.(), 15000);
    } catch (err) {
      error = err.message;
      await load();
    }
    busy = false;
  }

  async function disconnect() {
    await api('/integrations/proxmox', { method: 'DELETE' });
    await load();
    onchange?.();
  }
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
  {:else if st.connected}
    <div class="ok">✓ Connected to Proxmox</div>
    <div class="small muted mono">{st.url}</div>
    {#if st.fingerprint}<div class="small faint">Certificate pinned · {st.fingerprint.split(':').slice(0, 8).join(':')}…</div>{/if}
    <p>{st.nodes.join(', ')} · {st.guests} VMs and containers ({st.running} running)</p>
    {#if st.error}<p class="error small">Last check: {st.error}</p>{/if}
    {#if st.guests === 0 || st.error}
      <button class="left check" onclick={recheck} disabled={busy}>{busy ? 'Checking…' : 'Check again'}</button>
      <p class="small faint">No VMs or containers yet? Fix the permissions in Proxmox, then check again.</p>
      {#if error}<p class="error">{error}</p>{/if}
    {/if}
    <button class="danger ghost left" onclick={disconnect}>Disconnect and forget the token</button>
  {:else}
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
      <p class="small faint">The token is stored encrypted on this Scavenger only, and sent only to Proxmox.</p>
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
  button.primary { width: 100%; padding: 10px; }
  .ok { color: var(--positive); font-weight: 600; margin-top: var(--s4); }
  .check { margin-top: var(--s3); padding-left: 14px; }
</style>
