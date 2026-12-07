<script>
  // "Design how you want it": start from today's network, say what each network is for, pick rules,
  // and act on the differences Scavenger finds.
  import { api } from '../lib/api.js';
  let { onclose, onchange, onfocus, onedit } = $props();

  let d = $state(null);
  let busy = $state(false);
  let error = $state('');
  const ROLE = { main: 'Everyday devices', servers: 'Servers', iot: 'Smart devices', guest: 'Guests',
    management: 'Management', other: 'Other' };
  const ACTION = { add: 'Add to my design', remove: 'Remove from my design', update: 'Update my design', done: "It's done",
    ignore: 'Ignore' };
  const STATE = { missing: 'Missing', unexpected: 'New', misplaced: 'Moved', rule: 'Rule', unknown: "Can't check", plan: 'To do' };

  async function load() { d = await api('/design'); }
  $effect(() => { load().catch((e) => (error = e.message)); });

  async function run(fn) {
    busy = true;
    error = '';
    try { d = await fn(); onchange?.(); } catch (e) { error = e.message; }
    busy = false;
  }
  const adopt = async () => {
    await run(() => api('/design/adopt', { method: 'POST' }));
    if (d?.exists) onedit?.();
  };
  const setRole = (scope, role) => run(() => api('/design', { method: 'PATCH', body: { roles: { [scope]: role } } }));
  const setRule = (id, on) => run(() => api('/design', { method: 'PATCH', body: { rules: { [id]: on } } }));
  const act = (key, action) => run(() => api('/design/act', { method: 'POST', body: { key, action } }));
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Your design</h2>
  {#if error}<p class="error">{error}</p>{/if}
  {#if !d}
    <p class="muted">Loading…</p>
  {:else if !d.exists}
    <p class="muted">Tell Scavenger how your network should be, and it will tell you whenever reality drifts: a
      device goes missing, a new one appears, something ends up on the wrong network, or a rule is broken.</p>
    <button class="primary wide" onclick={adopt} disabled={busy}>Use my current network as the start</button>
    <p class="small faint">Next, you can move, add, connect and remove things. Every change is saved as a new version.</p>
  {:else}
    <button class="primary wide" onclick={onedit}>Edit on the drawing board</button>
    <h3>Differences</h3>
    {#if !d.findings.length}
      <p class="ok">✓ Your network matches your design.</p>
    {:else}
      <div class="list">
        {#each d.findings as f (f.key)}
          <div class="finding {f.state}">
            <button class="ghost what" onclick={() => onfocus?.(f)}>
              <span class="tag">{STATE[f.state]}</span>
              <span class="title">{f.title}</span>
              <span class="small muted">{f.explanation}</span>
            </button>
            <div class="row acts">
              {#each f.actions as a (a)}
                <button class={a === 'ignore' ? 'ghost small' : 'small'} disabled={busy} onclick={() => act(f.key, a)}>
                  {ACTION[a]}</button>
              {/each}
            </div>
          </div>
        {/each}
      </div>
    {/if}

    <h3>What each network is for</h3>
    {#each d.networks as n (n.scope)}
      <div class="row net">
        <span class="grow"><b>{n.name}</b> <span class="faint small">{n.subnet}</span></span>
        <select value={n.role} onchange={(e) => setRole(n.scope, e.currentTarget.value)} disabled={busy}>
          {#each d.roles as r (r)}<option value={r}>{ROLE[r]}</option>{/each}
        </select>
      </div>
    {/each}

    <h3>Rules</h3>
    {#each d.rules as r (r.id)}
      <label class="rule">
        <input type="checkbox" checked={r.enabled} disabled={busy} onchange={(e) => setRule(r.id, e.currentTarget.checked)} />
        <span><span class="title">{r.title}</span><br /><span class="small muted">{r.description}</span></span>
      </label>
    {/each}

    <p class="small faint hist">Design version {d.version} · {d.devices} devices ·
      {d.history[0]?.note}{d.history[0] ? ` (${new Date(d.history[0].created_at).toLocaleString()})` : ''}</p>
    <p class="small faint">Switch ports: open a switch on the map to say what's plugged into each port.</p>
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h3 { margin: var(--s5) 0 var(--s2); }
  .wide { width: 100%; padding: 10px; margin-top: var(--s3); }
  .ok { color: var(--positive); font-weight: 600; }
  .list { display: flex; flex-direction: column; gap: 10px; }
  .finding { border: 1px solid var(--line); border-radius: var(--r); padding: 10px 12px; }
  .finding.missing, .finding.rule { border-left: 3px solid var(--negative); }
  .finding.unexpected, .finding.misplaced { border-left: 3px solid var(--warn); }
  .finding.plan { border-left: 3px solid var(--accent); }
  .finding.unknown { border-left: 3px dashed var(--text-3); }
  .what { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 0; text-align: left;
          color: inherit; width: 100%; }
  .tag { font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-2); }
  .title { font-weight: 600; }
  .acts { margin-top: 8px; flex-wrap: wrap; gap: 6px; }
  .acts button { padding: 4px 10px; font-size: 12px; }
  .net { padding: 6px 0; border-bottom: 1px solid var(--line); }
  .net select { width: auto; }
  .rule { display: flex; gap: 10px; align-items: flex-start; font-size: 14px; font-weight: 400; color: var(--text);
          margin: 0 0 10px; }
  .rule input { width: auto; margin-top: 3px; }
  .hist { margin-top: var(--s5); }
</style>
