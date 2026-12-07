<script>
  // One public address: the path from the internet to a device at home.
  import { api } from '../lib/api.js';
  import { state as doorState, working } from '../lib/doors.js';
  import DevicePicker from './DevicePicker.svelte';
  let { door: d, tunnel, nodes, onclose, onopen, oncloudflare, onchange } = $props();
  let busy = $state(false);
  let error = $state('');

  async function leadsTo(entity) {
    busy = true;
    error = '';
    try {
      await api(`/doors/${encodeURIComponent(d.id)}/target`, { method: 'POST', body: { entity_id: entity } });
      await onchange?.();
    } catch (e) { error = e.message; }
    busy = false;
  }
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>{d.hostname}</h2>
  {#if d.path}<div class="small muted">Only {d.path}</div>{/if}
  <p class="state" class:warn={!working(d) || d.protection === 'open' || d.protection === 'partly'}>{doorState(d)}</p>
  <p class="small muted">
    {#if !working(d)}Nobody can reach this address right now.
    {:else if d.protection === 'open'}Anyone on the internet can open this. Whatever it leads to may still have its own login.
    {:else if d.protection === 'login'}Cloudflare asks for a login before letting anyone through.
    {:else if d.protection === 'partly'}Cloudflare asks for a login in some cases, but not all.
    {:else}The token can't read Cloudflare Access, so Scavenger can't tell whether a login is asked for.{/if}
  </p>
  <ol class="path">
    <li>Internet</li>
    <li>Cloudflare</li>
    <li>Tunnel <b>{d.tunnel}</b>{#each tunnel?.machines ?? [] as m, i (m.id)}{i ? ' and ' : ', running on '}<button class="ghost link" onclick={() => onopen(m.id)}>{m.name}</button>{/each}</li>
    <li>{#if d.target}<button class="ghost link" onclick={() => onopen(d.target.id)}>{d.target.name}</button>{#if d.target.presence === 'absent'} (gone){/if}{:else if d.elsewhere || d.corrected}Somewhere that isn't at home{:else}{d.host ?? 'Not known yet'}{/if}{d.port ? `, port ${d.port}` : ''}{#if d.app} · <b>{d.app}</b>{/if}</li>
  </ol>
  {#if tunnel && !tunnel.answered}
    <button class="ghost link" onclick={oncloudflare}>Say which machine runs this tunnel ›</button>
  {/if}
  <h3>Leads to</h3>
  <DevicePicker {nodes} value={d.target?.id ?? (d.corrected ? null : undefined)} disabled={busy} onpick={leadsTo} label="Device this address leads to" />
  <p class="small faint">{d.host ? `The tunnel sends it to ${d.host}${d.port ? `:${d.port}` : ''}. ` : 'This tunnel is set up in a file, so Cloudflare doesn\'t say where it leads. '}Change this if it's wrong.</p>
  {#if error}<p class="error">{error}</p>{/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h2 { overflow-wrap: anywhere; }
  h3 { margin: var(--s4) 0 var(--s2); }
  .state { font-weight: 600; margin: 8px 0 0; }
  .state.warn { color: var(--warn); }
  .path { padding-left: 18px; line-height: 1.9; overflow-wrap: anywhere; }
  .link { padding: 0; text-align: left; }
</style>
