<script>
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  let { onclose, onchange } = $props();
  let v = $state(null);
  let busy = $state(false);
  let error = $state('');

  async function run(path, options) {
    busy = true;
    error = '';
    try { v = await api(path, options); onchange?.(); } catch (e) { error = e.message; }
    busy = false;
  }
  $effect(() => { api('/version').then((r) => (v = r)).catch((e) => (error = e.message)); });
  const TEXT = { current: "✓ You have the latest version", ahead: 'Newer than the published version', unknown: 'Not checked yet' };
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>About Scavenger</h2>
  {#if !v}
    <p class={error ? 'error' : 'muted'}>{error || 'Loading…'}</p>
  {:else}
    <div class="big">{v.running}</div>
    <p class="state {v.state}">{v.state === 'update' ? `Version ${v.latest} is available` : TEXT[v.state]}</p>
    {#if v.checked_at}<p class="small faint">Checked {ago(v.checked_at)}</p>{/if}
    <button class={v.state === 'update' ? '' : 'primary'} disabled={busy} onclick={() => run('/version/check', { method: 'POST' })}>{busy ? 'Checking…' : 'Check now'}</button>
    {#if error || v.error}<p class="error small">{error || v.error}</p>{/if}
    <label class="auto">
      <input type="checkbox" checked={v.auto} disabled={busy} onchange={(e) => run('/version', { method: 'PATCH', body: { auto: e.currentTarget.checked } })} />
      <span>Check once a day<br /><span class="small muted">Downloads the public version list from GitHub. Nothing about your network is sent.</span></span>
    </label>
    {#if v.new.length}
      <h3>What's new</h3>
      {#each v.new as r (r.version)}
        <b>{r.version}</b>{#if r.date}<span class="small faint"> · {new Date(r.date).toLocaleDateString(undefined, { timeZone: 'UTC' })}</span>{/if}
        <ul>{#each r.changes as c, i (i)}<li>{c}</li>{/each}</ul>
      {/each}
      <h3>To update</h3>
      <p class="small muted">In the folder you installed Scavenger from:</p>
      <code class="cmd">docker compose pull && docker compose up -d</code>
      <p class="small faint">Your data and connections are kept. For a big update, download a backup first.</p>
    {/if}
    <h3>Something wrong, or missing?</h3>
    <p class="small muted"><a href="https://github.com/alexcfer2/project-scavenger/issues/new/choose" target="_blank" rel="noopener noreferrer">Tell us on GitHub ›</a> It's public, so leave out addresses and passwords, and check screenshots first.</p>
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h3 { margin: var(--s5) 0 var(--s2); }
  .state { font-weight: 600; margin: 4px 0; }
  .state.current { color: var(--positive); }
  .state.update { color: var(--accent); }
  .auto { display: flex; gap: 10px; align-items: flex-start; font-size: 14px; font-weight: 400; color: var(--text);
          margin: var(--s4) 0 0; }
  .auto input { width: auto; margin-top: 3px; }
  ul { padding-left: 18px; margin: 4px 0 12px; }
  .cmd { display: block; padding: 8px 10px; border-radius: var(--r-sm); background: var(--sidebar); font-family: var(--mono);
         font-size: 12px; overflow-x: auto; white-space: nowrap; user-select: all; }
</style>
