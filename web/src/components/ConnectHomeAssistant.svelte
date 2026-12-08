<script>
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  let { onclose, onchange } = $props();
  let st = $state(null);
  let made = $state(null); // the code, shown once
  let busy = $state(false);
  let error = $state('');
  let copied = $state(false);

  $effect(() => { api('/keys').then((r) => (st = r)).catch((e) => (error = e.message)); });
  async function run(fn) {
    busy = true;
    error = '';
    try { st = await fn(); onchange?.(); } catch (e) { error = e.message; }
    busy = false;
  }
  const make = () => run(async () => { const r = await api('/keys', { method: 'POST', body: {} }); made = r; return r; });
  const drop = (id) => run(() => api(`/keys/${id}`, { method: 'DELETE' }));
  async function copy() {
    try { await navigator.clipboard.writeText(made.code); } catch {
      document.querySelector('#hacode').select();
      document.execCommand('copy');
    }
    copied = true;
    setTimeout(() => (copied = false), 2000);
  }
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Home Assistant</h2>
  <p class="muted small">See what's different from your design, and what needs a look, in Home Assistant. Get told on your phone when something changes.</p>
  {#if !st}
    <p class={error ? 'error' : 'muted'}>{error || 'Loading…'}</p>
  {:else}
    {#each st.keys as k (k.id)}
      <div class="host row"><span class="grow"><b>{k.name}</b><br /><span class="small muted">{k.last_used ? `Last read ${ago(k.last_used)}` : 'Not used yet'}</span></span>
        <button class="ghost danger" disabled={busy} onclick={() => drop(k.id)}>Remove</button></div>
    {/each}
    <h3>1. Add Scavenger to Home Assistant</h3>
    <p class="small">In HACS, open <b>⋮ → Custom repositories</b>, add this as an <b>Integration</b>, download Scavenger, then restart Home Assistant.</p>
    <code class="cmd">https://github.com/alexcfer2/project-scavenger</code>
    <h3>2. Connect them</h3>
    <p class="small">In Home Assistant, open <b>Settings → Devices & services → Add integration → Scavenger</b>, and paste a code from here.</p>
    {#if made}
      <textarea id="hacode" readonly rows="5" onclick={(e) => e.currentTarget.select()}>{made.code}</textarea>
      <button onclick={copy}>{copied ? '✓ Copied' : 'Copy'}</button>
      <p class="small muted">Shown only now. Home Assistant will look for Scavenger at {made.address}, so that address should stay the same.</p>
    {:else}<button class="primary wide" onclick={make} disabled={busy}>Create a code</button>{/if}
    {#if error}<p class="error">{error}</p>{/if}
    <p class="small faint">The code can only read differences, alerts and your internet speed. It can't see your map or connections, and Scavenger gets no access to Home Assistant.</p>
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h3 { margin: var(--s5) 0 var(--s2); }
  .host { border: 1px solid var(--line); border-radius: var(--r); padding: 10px 14px; margin-bottom: 8px; }
  .wide { width: 100%; padding: 10px; }
  textarea { font-family: var(--mono); font-size: 12px; margin-bottom: 6px; }
  .cmd { display: block; padding: 8px 10px; border-radius: var(--r-sm); background: var(--sidebar); font-family: var(--mono); font-size: 12px; overflow-x: auto; white-space: nowrap; user-select: all; }
</style>
