<script>
  // Password, the secure address, and backups.
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  import { restore } from '../lib/restore.js';
  let { onclose } = $props();

  let st = $state(null);
  let busy = $state('');
  let error = $state({ at: '', text: '' });
  let done = $state('');
  let current = $state('');
  let fresh = $state('');
  let password = $state('');
  let passphrase = $state('');
  let again = $state('');
  let file = $state(null);
  let rpass = $state('');
  let rphrase = $state('');

  async function load() { st = await api('/security'); }
  $effect(() => { load().catch((e) => (error = { at: 'top', text: e.message })); });

  async function run(what, fn) {
    busy = what;
    error = { at: '', text: '' };
    done = '';
    try {
      const r = await fn();
      if (r) st = r;
      done = what;
    } catch (e) { error = { at: what, text: e.message }; }
    busy = '';
  }
  const change = (e) => {
    e.preventDefault();
    run('password', async () => {
      const r = await api('/security/password', { method: 'POST', body: { current, new: fresh } });
      current = '';
      fresh = '';
      return r;
    });
  };
  const out = () => run('out', () => api('/security/signout-others', { method: 'POST' }));
  const only = (v) => run('https', () => api('/security/https', { method: 'POST', body: { only: v } }));
  const make = (e) => {
    e.preventDefault();
    run('backup', async () => {
      const r = await fetch('/api/v1/backup', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password, passphrase }) });
      if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? 'That did not work. Try again.');
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement('a');
      a.href = url;
      a.download = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') ?? '')?.[1] ?? 'scavenger.scavenger';
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      password = '';
      passphrase = '';
      again = '';
      return api('/security');
    });
  };
  const bringBack = (e) => {
    e.preventDefault();
    run('restore', () => restore(file, { passphrase: rphrase, password: rpass }));
  };
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Security and backups</h2>
  {#if !st}
    <p class={error.text ? 'error' : 'muted'}>{error.text || 'Loading…'}</p>
  {:else}
    <h3>Backup</h3>
    <p class="small muted">One file with your map, design, history and connections. {st.last_backup ? `Last one: ${ago(st.last_backup)}.` : "You haven't made one yet."}</p>
    <form class="stack" onsubmit={make}>
      <div><label for="bp">Your Scavenger password</label><input id="bp" type="password" bind:value={password} autocomplete="current-password" /></div>
      <div><label for="bh">A passphrase for the file</label><input id="bh" type="password" bind:value={passphrase} autocomplete="new-password" /></div>
      <div><label for="ba">The passphrase again</label><input id="ba" type="password" bind:value={again} autocomplete="new-password" /></div>
      {#if error.at === 'backup'}<p class="error">{error.text}</p>{/if}
      {#if done === 'backup'}<p class="ok">✓ Saved to your downloads. Keep it somewhere other than this machine.</p>{/if}
      <button class="primary wide" disabled={!!busy || !password || passphrase.length < 10 || passphrase !== again}>{busy === 'backup' ? 'Preparing…' : 'Download backup'}</button>
      <p class="small warn">Keep the passphrase safe (at least 10 characters). Without it, nobody can open the backup, including you.</p>
    </form>
    <details>
      <summary>Restore a backup</summary>
      <form class="stack" onsubmit={bringBack}>
        <p class="small muted">Replaces everything here with what's in the backup, then restarts. You'll sign in with the password from that backup.</p>
        <input type="file" accept=".scavenger" aria-label="Backup file" onchange={(e) => (file = e.currentTarget.files[0])} />
        <div><label for="rh">The file's passphrase</label><input id="rh" type="password" bind:value={rphrase} autocomplete="off" /></div>
        <div><label for="rp">Your Scavenger password now</label><input id="rp" type="password" bind:value={rpass} autocomplete="current-password" /></div>
        {#if error.at === 'restore'}<p class="error">{error.text}</p>{/if}
        <button class="wide danger" disabled={!!busy || !file || !rphrase || !rpass}>{busy === 'restore' ? 'Restoring…' : 'Replace everything with this backup'}</button>
      </form>
    </details>

    <h3>Secure address</h3>
    {#if st.secure}
      <p class="small"><span class="ok">✓ Encrypted.</span> Nobody on your network can read what you type here.</p>
      <label class="check"><input type="checkbox" checked={st.https_only} disabled={!!busy} onchange={(e) => only(e.currentTarget.checked)} /> Always use the secure address</label>
    {:else if st.https_port}
      <p class="small muted">This page isn't encrypted, so your password could be read by someone on your own network. The secure address is encrypted.</p>
      <p class="small muted">Your browser will warn you the first time, because Scavenger made the certificate itself. Choose to continue, and bookmark the new address.</p>
      <a class="btn wide" href={`https://${location.hostname}:${st.https_port}/`}>Open the secure address</a>
    {:else}
      <p class="small muted">The secure address isn't running. Scavenger's log says why.</p>
    {/if}
    {#if error.at === 'https'}<p class="error">{error.text}</p>{/if}

    <h3>Password</h3>
    <form class="stack" onsubmit={change}>
      <input type="text" value={st.username} autocomplete="username" hidden />
      <div><label for="pc">Current password</label><input id="pc" type="password" bind:value={current} autocomplete="current-password" /></div>
      <div><label for="pn">New password</label><input id="pn" type="password" bind:value={fresh} autocomplete="new-password" /></div>
      {#if error.at === 'password'}<p class="error">{error.text}</p>{/if}
      {#if done === 'password'}<p class="ok">✓ Changed. Everywhere else has been signed out.</p>{/if}
      <button class="wide" disabled={!!busy || !current || fresh.length < 10}>Change password</button>
    </form>

    <h3>Signed in</h3>
    <p class="small muted">{st.signed_in === 1 ? 'Only here.' : `In ${st.signed_in} browsers, including this one.`}</p>
    {#if st.signed_in > 1}<button class="wide" onclick={out} disabled={!!busy}>Sign out everywhere else</button>{/if}
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h3 { margin: var(--s5) 0 var(--s2); }
  p { margin: 4px 0 8px; }
  .wide { width: 100%; padding: 10px; display: block; text-align: center; text-decoration: none; box-sizing: border-box; }
  .ok { color: var(--positive); font-weight: 600; }
  .warn { color: var(--warn); }
  details { margin-top: var(--s4); }
  summary { cursor: pointer; color: var(--accent); font-weight: 600; margin-bottom: 8px; }
  .check { display: flex; gap: 8px; align-items: center; font-size: 14px; font-weight: 400; color: var(--text); }
  .check input { width: auto; }
</style>
