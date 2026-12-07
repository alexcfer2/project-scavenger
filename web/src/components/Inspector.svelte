<script>
  import { api } from '../lib/api.js';
  import { ago, iconPath, label } from '../lib/devices.js';
  import { state as doorState, working } from '../lib/doors.js';
  import { speed } from '../lib/layout.js';
  import DeviceHealth from './DeviceHealth.svelte';
  import MapSwitch from './MapSwitch.svelte';
  let { id, onclose, onrouter, onproxmox, onopen, onedit, home = null, ondocker, onnas, designExists = false, tailscale = null, ontailscale, doors = [], onchange } = $props();
  const apps = $derived(home?.apps?.[id]);
  let saving = $state(false);
  let tsError = $state('');
  async function notTailscale() {
    tsError = '';
    try {
      await api(`/remote/${encodeURIComponent(tailscale.id.slice(3))}/same`, { method: 'POST', body: { entity_id: null } });
      onchange?.();
    } catch (e) { tsError = e.message; }
  }
  async function expect(value) {
    saving = true;
    await api(`/design/devices/${id}`, { method: 'POST', body: { expect: value } });
    d = await api(`/devices/${id}`);
    saving = false;
    onchange?.();
  }
  let d = $state(null);
  let error = $state('');
  $effect(() => {
    d = null;
    error = '';
    api(`/devices/${id}`).then((r) => (d = r)).catch((e) => (error = e.message));
  });
  const SOURCES = { 'arp-sweep': 'network sweep', 'tcp-connect': 'port check', mdns: 'mDNS', dns: 'DNS',
    routes: 'routing table', proxmox: 'Proxmox' };
</script>

<aside class="card inspector">
  <div class="row top">
    <button class="ghost back" onclick={onclose} aria-label="Close">‹ Back</button>
    <div class="grow"></div>
    <button class="ghost edit" onclick={() => onedit?.(id)}>Edit</button>
  </div>
  {#if error}
    <p class="error">{error}</p>
  {:else if !d}
    <p class="muted">Loading…</p>
  {:else}
    <div class="row head">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d={iconPath(d.category)} /></svg>
      <div>
        <h2>{d.name}</h2>
        <div class="muted small">{label(d.category)}{d.product ? ` · ${d.product}` : ''}</div>
      </div>
    </div>
    {#if d.web.length}
      <div class="links">
        {#each d.web as w, i (w.url)}
          <a class={i === 0 ? 'open primary' : 'open'} href={w.url} target="_blank" rel="noopener noreferrer">
            Open {i === 0 && d.product ? d.product : w.title || 'web page'} ↗
            <span class="url">{w.url.replace(/\/$/, '')}{w.secure ? '' : ' · not secure'}</span>
          </a>
        {/each}
      </div>
    {/if}
    {#if d.category === 'router'}
      <button class="ghost manage" onclick={onrouter}>Router connection ›</button>
    {/if}
    {#if d.host}
      <button class="ghost manage" onclick={() => onopen?.(d.host.id)}>
        {d.host.kind ?? 'VM'} {d.host.vmid} on {d.host.name} ›</button>
    {/if}
    {#if d.category === 'hypervisor'}
      {#if d.guests.length}
        <h3 class="gh">Runs {d.guests.length} VMs and containers</h3>
        <ul class="guests">
          {#each d.guests as g (g.vmid)}
            <li class:off={g.status !== 'running'}><span class="dot"></span>{g.name}
              <span class="faint small">{g.kind} {g.vmid}{g.status !== 'running' ? ` · ${g.status}` : ''}</span></li>
          {/each}
        </ul>
      {:else}
        <button class="ghost manage" onclick={onproxmox}>Connect Proxmox to see its VMs and containers ›</button>
      {/if}
    {/if}
    {#if apps}
      <h3 class="gh">{apps.apps.length} Docker {apps.apps.length === 1 ? 'app' : 'apps'}</h3>
      {#if apps.error}<p class="small caution">{apps.error}</p>{/if}
      <ul class="apps">
        {#each apps.apps as a (a.name)}
          <li><span class="grow"><b>{a.name}</b>{#if a.image}<br /><span class="small muted">{a.image}</span>{/if}</span>
            <span class="small muted">{[...new Set(a.ports.filter((p) => !p.local).map((p) => p.port))].slice(0, 4).join(', ')}</span></li>
        {/each}
      </ul>
      <button class="ghost manage" onclick={() => ondocker?.(id)}>Docker connection ›</button>
    {:else if ['server', 'nas', 'computer'].includes(d.category)}
      <button class="ghost manage" onclick={() => ondocker?.(id)}>Show its Docker apps ›</button>
    {/if}
    {#if d.category === 'nas'}
      <button class="ghost manage" onclick={() => onnas?.(id)}>{home?.nas?.includes(id) ? 'NAS connection' : 'Connect to see its storage and health'} ›</button>
    {/if}
    {#if doors.length}
      <h3 class="gh">Reachable from the internet</h3>
      {#each doors as x (x.id)}
        <button class="ghost manage" onclick={() => onopen?.(x.id)}>{x.label} ›<br /><span class="small" class:caution={!working(x) || x.protection !== 'login'}>{doorState(x)}</span></button>
      {/each}
    {/if}
    {#if tailscale}
      <div class="small muted">Also on Tailscale as <b>{tailscale.name}</b>{tailscale.address ? ` (${tailscale.address})` : ''}
        · {tailscale.online ? 'online' : 'offline'}</div>
      <button class="ghost manage small" onclick={notTailscale}>That's not the same device</button>
      {#if tsError}<p class="error small">{tsError}</p>{/if}
    {/if}
    {#if d.category === 'router' && ontailscale}
      <button class="ghost manage" onclick={ontailscale}>Tailscale connection ›</button>
    {/if}
    <p class="why small muted">
      {#if d.category === 'unknown'}Scavenger couldn't tell what this is yet. <button class="ghost inline" onclick={() => onedit?.(id)}>Tell it</button>
      {:else}Identified because {d.category_reason}.{/if}
    </p>
    {#if home?.health?.[id]}<DeviceHealth {id} health={home.health[id]} />{/if}
    {#if d.hardware?.system}
      <h3 class="gh">Hardware</h3>
      <dl class="hw">
        {#if d.hardware.system.model}<dt>Model</dt><dd>{d.hardware.system.model}</dd>{/if}
        {#if d.hardware.system.cpu}<dt>Processor</dt><dd>{d.hardware.system.cpu}{d.hardware.system.cores ? ` · ${d.hardware.system.cores} threads` : ''}</dd>{/if}
        {#if d.hardware.system.memory_gb}<dt>Memory</dt><dd>{d.hardware.system.memory_gb} GB</dd>{/if}
        {#if d.hardware.system.version}<dt>{d.hardware.system.product ?? 'Version'}</dt><dd>{d.hardware.system.version}{d.hardware.system.update ? ' · update available' : ''}</dd>{/if}
        {#if d.hardware.system.temperature}<dt>Temperature</dt><dd>{d.hardware.system.temperature} °C</dd>{/if}
        {#each d.hardware.volumes ?? [] as v (v.name)}<dt>{v.name}</dt><dd class:caution={v.used >= 90}>{v.used}% of {v.total_gb >= 1000 ? `${(v.total_gb / 1000).toFixed(1)} TB` : `${v.total_gb} GB`} used</dd>{/each}
        {#each (d.hardware.pools ?? []).filter((x) => x.state !== 'ok') as x (x.name)}<dt>{x.name}</dt><dd class="caution">{{ degraded: 'Degraded', crashed: 'Crashed', busy: 'Working on it' }[x.state]}</dd>{/each}
        {#if d.hardware.disks?.length}{@const bad = d.hardware.disks.filter((x) => x.state !== 'ok')}<dt>Disks</dt><dd class:caution={bad.length}>{bad.length ? `${bad.map((x) => x.name).join(', ')} failing` : `${d.hardware.disks.length} healthy`}</dd>{/if}
        {#if d.hardware.system.uptime}<dt>Running for</dt><dd>{d.hardware.system.uptime}</dd>{/if}
      </dl>
    {/if}
    {#if d.hardware?.nics?.length}
      <h3 class="gh">Network ports</h3>
      <ul class="nics">
        {#each d.hardware.nics as n (n.nic + n.network)}
          <li class:slow={n.speed_mbit && n.speed_mbit < 1000}>
            <span class="mono">{n.nic}</span><span class="grow">{n.network}</span>
            <span>{n.link !== 'up' ? 'down' : speed(n.speed_mbit) || '—'}</span>
          </li>
        {/each}
      </ul>
    {/if}
    {#if designExists && d.design}
      <h3 class="gh">In your design</h3>
      <div class="segmented">
        <button class:on={d.design.expect === 'present'} disabled={saving} onclick={() => expect('present')}>Expected</button>
        <button class:on={d.design.expect === 'offline_ok'} disabled={saving} onclick={() => expect('offline_ok')}>May be off</button>
        <button class:on={d.design.expect === 'none'} disabled={saving} onclick={() => expect('none')}>Not in design</button>
      </div>
      {#if d.category === 'switch' && home?.drawn}
        <h3 class="gh">Switch ports</h3>
        {#key id}<MapSwitch {id} {home} {onchange} />{/key}
      {/if}
    {/if}
    <dl>
      {#if d.maker}<dt>Made by</dt><dd>{d.maker}</dd>{/if}
      {#if d.addresses.length}<dt>Address</dt><dd class="mono">{d.addresses.join(', ')}</dd>{/if}
      {#if d.macs.length}<dt>Hardware address</dt><dd class="mono">{d.macs.join(', ')}</dd>{/if}
      {#if d.names.length}<dt>Names</dt><dd>{d.names.join(', ')}</dd>{/if}
      <dt>Open ports</dt><dd>{d.ports.length ? d.ports.join(', ') : 'None found'}</dd>
      {#if d.services.length}<dt>Advertises</dt><dd>{d.services.join(', ')}</dd>{/if}
      <dt>Status</dt>
      <dd>{d.presence === 'present' ? 'On the network' : d.presence === 'stale' ? 'Not seen lately' : d.presence === 'absent' ? 'Gone' : 'Unknown'}
        {#if d.last_seen}<span class="muted"> · seen {ago(d.last_seen)}</span>{/if}</dd>
      {#if d.first_seen}<dt>First seen</dt><dd>{new Date(d.first_seen).toLocaleString()}</dd>{/if}
      <dt>Learned from</dt><dd>{d.sources.map((s) => SOURCES[s] ?? s).join(', ')}</dd>
    </dl>
  {/if}
</aside>

<style>
  .inspector { height: 100%; overflow-y: auto; }
  .top { margin: -8px 0 8px -12px; }
  .back { padding-left: 12px; }
  .edit { margin-right: -12px; }
  .inline { padding: 0; font-size: inherit; }
  .head { gap: 12px; }
  .head svg { width: 32px; height: 32px; fill: none; stroke: var(--accent); stroke-width: 1.5; stroke-linecap: round;
              stroke-linejoin: round; flex: none; }
  .why { margin: 12px 0 16px; }
  .manage { padding-left: 0; margin-top: 8px; display: block; text-align: left; }
  .caution { color: var(--warn); }
  .gh { margin: 16px 0 8px; }
  .hw { margin-bottom: 8px; }
  .segmented { margin-bottom: 8px; }
  .nics { list-style: none; padding: 0; margin: 0 0 16px; display: flex; flex-direction: column; gap: 6px; }
  .nics li { display: flex; gap: 12px; align-items: baseline; }
  .nics li .mono { width: 64px; color: var(--text-2); }
  .nics li.slow span:last-child { color: var(--warn); font-weight: 600; }
  .guests { list-style: none; padding: 0; margin: 0 0 12px; display: flex; flex-direction: column; gap: 6px; }
  .guests li { display: flex; align-items: baseline; gap: 8px; }
  .guests .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--positive); flex: none; }
  .guests li.off { color: var(--text-2); }
  .guests li.off .dot { background: var(--text-3); }
  .links { display: flex; flex-direction: column; gap: 8px; margin-top: 16px; }
  .open { display: flex; flex-direction: column; padding: 10px 14px; border-radius: var(--r-sm); border: 1px solid var(--line);
          text-decoration: none; color: var(--accent); font-weight: 600; }
  .open.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  .open .url { font-weight: 400; font-size: 12px; opacity: 0.8; font-family: var(--mono); overflow-wrap: anywhere; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 8px 16px; margin: 0; }
  dt { font-size: 12px; color: var(--text-2); }
  dd { margin: 0; word-break: break-word; }
  .apps { list-style: none; padding: 0; margin: 8px 0; }
  .apps li { display: flex; gap: 10px; align-items: baseline; padding: 6px 0; border-bottom: 1px solid var(--line); }
  .apps .grow { min-width: 0; overflow-wrap: anywhere; }
</style>
