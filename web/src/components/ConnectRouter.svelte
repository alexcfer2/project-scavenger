<script>
  import { api } from '../lib/api.js';
  let { onclose, onchange } = $props();

  let st = $state(null);
  let url = $state('');
  let key = $state('');
  let secret = $state('');
  let fileName = $state('');
  let paste = $state(false);
  let busy = $state(false);
  let error = $state('');

  async function load() {
    st = await api('/integrations/opnsense');
    if (!url) url = st.url ?? st.suggested_url ?? '';
  }
  $effect(() => { load().catch((e) => (error = e.message)); });

  function parse(text) {
    const v = {};
    for (const line of text.split(/\r?\n/).slice(0, 20)) {
      const i = line.indexOf('=');
      if (i > 0) v[line.slice(0, i).trim().toLowerCase()] = line.slice(i + 1).trim();
    }
    return v;
  }

  async function pick(e) {
    error = '';
    const file = e.currentTarget.files?.[0];
    if (!file) return;
    if (file.size > 4096) { error = "That file is too big to be OPNsense's apikey.txt."; return; }
    const v = parse(await file.text());
    if (!v.key || !v.secret) { error = "That doesn't look like OPNsense's apikey.txt (it has key= and secret= lines)."; return; }
    key = v.key;
    secret = v.secret;
    fileName = file.name;
  }

  async function connect(e) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      st = await api('/integrations/opnsense', { method: 'POST', body: { url, key, secret } });
      key = secret = '';
      onchange?.();
    } catch (err) {
      error = err.message;
    }
    busy = false;
  }

  async function recheck() {
    busy = true;
    error = '';
    try {
      st = await api('/integrations/opnsense/check', { method: 'POST' });
      onchange?.();
    } catch (err) {
      error = err.message;
    }
    busy = false;
  }

  async function disconnect() {
    await api('/integrations/opnsense', { method: 'DELETE' });
    fileName = '';
    await load();
    onchange?.();
  }

  const short = (fp) => (fp ? fp.split(':').slice(0, 8).join(':') + '…' : '');
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Connect your router</h2>
  <p class="muted small">
    With a read-only key, Scavenger sees every network on your OPNsense router (Wi-Fi, guests, smart devices),
    the devices on them, and your internet connection. It never changes anything.
  </p>

  {#if !st}
    <p class="muted">Loading…</p>
  {:else if st.connected}
    <div class="ok">✓ Connected to OPNsense</div>
    <div class="small muted mono">{st.url}</div>
    {#if st.fingerprint}<div class="small faint">Certificate pinned · {short(st.fingerprint)}</div>{/if}
    {#if st.cert_expires && new Date(st.cert_expires) < new Date()}
      <p class="note small">OPNsense's own web certificate expired on {new Date(st.cert_expires).toLocaleDateString()}.
        Scavenger still trusts it because it's pinned, but your browser will warn you. You can create a new one in
        OPNsense under System → Trust → Certificates; then connect Scavenger again.</p>
    {/if}
    <h3>What Scavenger can read</h3>
    <ul class="caps">
      {#each Object.entries(st.capabilities) as [id, c] (id)}
        <li class:no={c.status !== 'ok'}>
          <span class="mark">{c.status === 'ok' ? '✓' : '–'}</span>
          <span><span class="what">{c.gives}</span>
            {#if c.status !== 'ok'}<span class="small muted"> Add the privilege “{c.privilege}” to the scavenger user to include this.</span>{/if}
          </span>
        </li>
      {/each}
    </ul>
    {#if Object.values(st.capabilities).some((c) => c.status !== 'ok')}
      <button class="left check" onclick={recheck} disabled={busy}>{busy ? 'Checking…' : 'Check again'}</button>
      <p class="small faint">After adding privileges in OPNsense, check again. No need to upload the key again.</p>
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
    <button class="danger ghost left" onclick={disconnect}>Disconnect and forget the key</button>
  {:else}
    <details>
      <summary>How to create a read-only key (2 minutes)</summary>
      <ol class="small">
        <li>In OPNsense: <b>System → Access → Users → +</b>. Username <code>scavenger</code>, tick “Generate a scrambled password”. Save.</li>
        <li>Edit the user → <b>Effective Privileges</b>. Add only: {#each Object.values(st.capabilities) as c, i (c.privilege)}{i ? ', ' : ''}<i>{c.privilege}</i>{/each}.</li>
        <li>Same user → <b>API keys → +</b>. Your browser downloads <code>apikey.txt</code>.</li>
      </ol>
    </details>
    <form class="stack" onsubmit={connect}>
      <div>
        <label for="rurl">Router address</label>
        <input id="rurl" bind:value={url} placeholder="https://192.168.1.1" autocomplete="off" spellcheck="false" />
      </div>
      {#if !paste}
        <div>
          <label for="rfile">API key file</label>
          <label class="drop" for="rfile">
            {#if fileName}✓ {fileName} loaded{:else}Choose apikey.txt{/if}
          </label>
          <input id="rfile" class="sr-only" type="file" accept=".txt,text/plain" onchange={pick} />
          <button type="button" class="ghost left small" onclick={() => (paste = true)}>Paste the key instead</button>
        </div>
      {:else}
        <div><label for="rkey">Key</label><input id="rkey" bind:value={key} autocomplete="off" spellcheck="false" /></div>
        <div><label for="rsec">Secret</label><input id="rsec" type="password" bind:value={secret} autocomplete="off" /></div>
      {/if}
      {#if error}<p class="error">{error}</p>{/if}
      <button class="primary" disabled={busy || !url || !key || !secret}>{busy ? 'Connecting…' : 'Connect'}</button>
      <p class="small faint">The key is stored encrypted on this Scavenger only, and sent only to this router.</p>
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
  .drop { display: block; border: 1.5px dashed var(--line); border-radius: var(--r); padding: 18px; text-align: center;
          color: var(--accent); font-weight: 600; font-size: 14px; cursor: pointer; margin: 0; }
  .drop:hover { background: var(--accent-soft); }
  .left { padding-left: 0; }
  .check { margin-top: var(--s4); padding-left: 14px; }
  button.primary { width: 100%; padding: 10px; }
  .ok { color: var(--positive); font-weight: 600; margin-top: var(--s4); }
  .note { background: var(--warn-soft); color: var(--warn); border-radius: var(--r-sm); padding: 10px 12px; margin: 10px 0 0; }
  .caps { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }
  .caps li { display: flex; gap: 10px; }
  .mark { color: var(--positive); font-weight: 700; width: 12px; flex: none; }
  .caps li.no .mark { color: var(--text-3); }
  .caps li.no .what { color: var(--text-2); }
</style>
