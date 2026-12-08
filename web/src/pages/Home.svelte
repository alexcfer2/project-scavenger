<script>
  import { onDestroy, onMount } from 'svelte';
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  import NetworkMap from '../components/NetworkMap.svelte';
  import Inspector from '../components/Inspector.svelte';
  import ConnectRouter from '../components/ConnectRouter.svelte';
  import ConnectTailscale from '../components/ConnectTailscale.svelte';
  import ConnectCloudflare from '../components/ConnectCloudflare.svelte';
  import Connections from '../components/Connections.svelte';
  import ConnectWireguard from '../components/ConnectWireguard.svelte';
  import VpnPanel from '../components/VpnPanel.svelte';
  import HealthPanel from '../components/HealthPanel.svelte';
  import SecurityPanel from '../components/SecurityPanel.svelte';
  import ConnectHomeAssistant from '../components/ConnectHomeAssistant.svelte';
  import ConnectNas from '../components/ConnectNas.svelte';
  import ConnectDocker from '../components/ConnectDocker.svelte';
  import VersionPanel from '../components/VersionPanel.svelte';
  import DoorPanel from '../components/DoorPanel.svelte';
  import RemotePanel from '../components/RemotePanel.svelte';
  import ConnectProxmox from '../components/ConnectProxmox.svelte';
  import MapSwitch from '../components/MapSwitch.svelte';
  import EditDevice from '../components/EditDevice.svelte';
  import DesignBoard from '../components/DesignBoard.svelte';
  import DesignPanel from '../components/DesignPanel.svelte';

  let { user, onlogout } = $props();

  let home = $state(null);
  let error = $state('');
  let selected = $state(null);
  let focus = $state(null); // the insight whose devices are highlighted
  let allNoticed = $state(false); // not only the first few insights
  let menu = $state(false);
  let panel = $state(null); // e.g. 'connect-router'
  let dockerFor = $state(null); // the machine whose Docker is being connected
  let editIds = $state([]); // devices being named
  let drawing = $state(false); // the drawing board is open
  let health = $state(null); // the Health panel's own, fuller picture
  async function loadHealth() { try { health = await api('/health'); } catch { /* the next try may work */ } }
  $effect(() => {
    if (panel !== 'health') return;
    loadHealth();
    const t = setInterval(loadHealth, 30000);
    return () => clearInterval(t);
  });
  // While tracking, the map shows how each device answers.
  const pings = $derived((panel === 'health' && health?.ping ? health.devices : home?.health) ?? {});
  const graph = $derived(home ? { ...home.graph, nodes: home.graph.nodes.map((n) => (pings[n.id] ? { ...n, health: pings[n.id] } : n)) } : null);
  let slim = $state(false); // side panel hidden: more room for the map; it comes over the map when needed
  try { slim = localStorage.getItem('scavenger-slim') === '1'; } catch { /* private window */ }
  function setSlim(v) {
    slim = v;
    if (v) { selected = null; panel = null; focus = null; }
    try { localStorage.setItem('scavenger-slim', v ? '1' : '0'); } catch { /* private window */ }
  }
  let timer;

  const highlight = $derived(new Set(focus?.entities ?? []));
  const remoteDevice = $derived(home?.remote?.devices.find((d) => d.id === selected));
  const door = $derived(home?.public?.doors.find((d) => d.id === selected));
  const vpnPeer = $derived(home?.vpn.flatMap((v) => v.peers.map((p) => ({ ...p, machine: v.machine }))).find((p) => p.id === selected));
  const drawnItem = $derived(home?.drawn?.items.find((d) => d.id === selected));
  const plugged = $derived(drawnItem ? home.drawn.links.filter((l) => l.includes(selected)).map((l) => (l[0] === selected ? l[1] : l[0]))
    .map((id) => [...home.graph.nodes, ...home.drawn.items].find((n) => n.id === id)?.name).filter(Boolean) : []);
  const scanning = $derived(home?.scan.running ?? false);
  const firstScan = $derived(home && home.summary.devices === 0 && (scanning || !home.scan.last_finished));

  async function load() {
    try {
      home = await api('/home');
      error = '';
    } catch (e) {
      if (e.status === 401) return onlogout();
      error = e.message;
    }
    clearTimeout(timer);
    timer = setTimeout(load, home?.scan.running ? 2000 : 60000);
  }
  onMount(load);
  onDestroy(() => clearTimeout(timer));

  async function scanNow() {
    await api('/scans', { method: 'POST' });
    setTimeout(load, 500);
  }
  async function signOut() {
    await api('/logout', { method: 'POST' });
    onlogout();
  }
  function openStep(id) {
    selected = null;
    if (id === 'name-devices') {
      editIds = home.graph.nodes.filter((n) => n.category === 'unknown' && n.presence !== 'absent').map((n) => n.id);
      panel = 'edit';
    } else {
      panel = id;
    }
  }
  async function hide(i) {
    await api('/insights/dismiss', { method: 'POST', body: { rule: i.rule, state: i.dismiss } });
    focus = null;
    load();
  }
  async function unhide() {
    await api('/insights/restore', { method: 'POST' });
    load();
  }
  function toggleInsight(i) {
    focus = focus === i ? null : i;
    selected = null;
  }
</script>

<div class="app">
  <header class="row">
    <img src="/icon.svg" alt="" class="logo" />
    <strong class="brand">Scavenger</strong>
    <div class="grow"></div>
    {#if home && !firstScan}
      <button class="scan" onclick={scanNow} disabled={scanning}>{scanning ? 'Scanning…' : 'Scan now'}</button>
    {/if}
    <div class="account">
      <button class="avatar" onclick={() => (menu = !menu)} aria-label="Account" aria-expanded={menu}>
        {user.name.trim().charAt(0).toUpperCase()}
        {#if home?.version.update}<span class="update" title="Update available"></span>{/if}
      </button>
      {#if menu}
        <div class="menu card">
          <div class="small muted">Signed in as</div>
          <div class="who">{user.name}</div>
          <button class="ghost" onclick={() => { panel = 'connections'; selected = null; menu = false; }}>Connections</button>
          <button class="ghost" onclick={() => { panel = 'security'; selected = null; menu = false; }}>Security and backups</button>
          {#if home}<button class="ghost" onclick={() => { panel = 'version'; selected = null; menu = false; }}>Scavenger {home.version.running}{home.version.update ? ' · update available' : ''}</button>{/if}
          <button class="ghost danger" onclick={signOut}>Sign out</button>
        </div>
      {/if}
    </div>
  </header>

  {#if error}
    <div class="center"><p class="error">{error}</p></div>
  {:else if !home}
    <div class="center muted">Loading…</div>
  {:else if firstScan}
    <div class="center first">
      <div class="pulse"></div>
      <h1>Looking around your network…</h1>
      <p class="muted">{home.scan.devices_found ? `${home.scan.devices_found} devices so far` : 'This takes about a minute.'}</p>
    </div>
  {:else}
    <main class:slim>
      <section class="mapcol">
        <div class="summary">
          <div class="big">{home.summary.devices}</div>
          <div class="grow">
            <div><strong>devices on your {home.summary.networks.length > 1 ? `${home.summary.networks.length} networks` : 'network'}</strong></div>
            <div class="muted small">
              {home.summary.unknown ? `${home.summary.identified} identified, ${home.summary.unknown} not yet` : 'All identified'}
              {scanning ? '· scanning now…' : home.scan.last_finished ? `· checked ${ago(home.scan.last_finished)}` : ''}
            </div>
          </div>
          {#if home.design?.exists}<button onclick={() => (drawing = true)}>Edit design</button>{/if}
          <button onclick={() => { selected = null; focus = null; panel = panel === 'health' ? null : 'health'; }}>Health</button>
          <button class="wide-only" onclick={() => setSlim(!slim)} aria-expanded={!slim}>{slim ? '‹ Show panel' : 'Hide panel ›'}</button>
        </div>
        <div class="mapbox card">
          <NetworkMap {graph} summary={home.summary} remote={home.remote} open={home.public} drawn={home.drawn} nics={home.nics} vpn={home.vpn} wide={slim} {highlight} {selected}
                      onselect={(id) => { selected = id; if (id) { focus = null; panel = null; } }} />
        </div>
      </section>

      <section class="side" class:needed={selected || panel}>
        {#if panel === 'connections'}
          <Connections connections={home.connections} onclose={() => (panel = null)} onopen={(p) => { dockerFor = null; panel = p; }} />
        {:else if panel === 'security'}
          <SecurityPanel onclose={() => (panel = null)} />
        {:else if panel === 'health'}
          <HealthPanel h={health} nodes={home.graph.nodes} onclose={() => (panel = null)} onchange={(v) => { health = v; load(); }} onopen={(id) => { selected = id; panel = null; }} />
        {:else if panel === 'connect-wireguard'}
          <ConnectWireguard nodes={home.graph.nodes} onclose={() => (panel = null)} onchange={load} />
        {:else if panel === 'connect-ha'}
          <ConnectHomeAssistant onclose={() => (panel = null)} onchange={load} />
        {:else if panel === 'connect-nas'}
          <ConnectNas nodes={home.graph.nodes} device={dockerFor} onclose={() => (panel = null)} onchange={load} onopen={(id) => { selected = id; panel = null; }} />
        {:else if panel === 'connect-docker'}
          <ConnectDocker nodes={home.graph.nodes} device={dockerFor} onclose={() => (panel = null)} onchange={load} onopen={(id) => { selected = id; panel = null; }} />
        {:else if panel === 'connect-router'}
          <ConnectRouter onclose={() => (panel = null)} onchange={load} />
        {:else if panel === 'connect-proxmox'}
          <ConnectProxmox onclose={() => (panel = null)} onchange={load} />
        {:else if panel === 'connect-tailscale'}
          <ConnectTailscale onclose={() => (panel = null)} onchange={load} onopen={(id) => { selected = id; panel = null; }} />
        {:else if panel === 'connect-cloudflare'}
          <ConnectCloudflare nodes={home.graph.nodes} onclose={() => (panel = null)} onchange={load} onopen={(id) => { selected = id; panel = null; }} />
        {:else if panel === 'version'}
          <VersionPanel onclose={() => (panel = null)} onchange={load} />
        {:else if panel === 'design' && !drawing}
          <DesignPanel onclose={() => (panel = null)} onchange={load} onfocus={(f) => { focus = f; }} onedit={() => (drawing = true)} />
        {:else if panel === 'edit'}
          <EditDevice ids={editIds} onclose={() => (panel = null)} onchange={load} />
        {:else if door}
          <DoorPanel {door} tunnel={home.public.tunnels.find((t) => t.id === door.tunnel_id)} nodes={home.graph.nodes}
                     onclose={() => (selected = null)} onopen={(id) => (selected = id)} onchange={load}
                     oncloudflare={() => { panel = 'connect-cloudflare'; selected = null; }} />
        {:else if remoteDevice}
          <RemotePanel device={remoteDevice} onclose={() => (selected = null)} onopen={(id) => (selected = id)} onchange={load} />
        {:else if vpnPeer}
          {#key vpnPeer.id}<VpnPanel peer={vpnPeer} nodes={home.graph.nodes} onclose={() => (selected = null)} onopen={(id) => (selected = id)} onchange={load} />{/key}
        {:else if drawnItem}
          <aside class="card drawn">
            <button class="ghost back" onclick={() => (selected = null)}>‹ Back</button>
            <h2>{drawnItem.name}</h2>
            <p class="muted">You added this. Scavenger can't see it on the network.</p>
            {#if plugged.length && drawnItem.category !== 'switch'}<p><span class="muted">Connected to</span> {plugged.join(', ')}</p>{/if}
            {#if drawnItem.category === 'switch'}{#key selected}<MapSwitch id={selected} {home} onchange={load} />{/key}{/if}
            <button class="edit" onclick={() => (drawing = true)}>Edit design</button>
          </aside>
        {:else if selected && !/^(ts|cf|new|wg):/.test(selected)}
          <Inspector id={selected} onclose={() => (selected = null)}
                     onrouter={() => { panel = 'connect-router'; selected = null; }}
                     onproxmox={() => { panel = 'connect-proxmox'; selected = null; }}
                     onopen={(id) => (selected = id)}
                     onedit={(id) => { editIds = [id]; panel = 'edit'; selected = null; }}
                     {home} onnas={(id) => { dockerFor = id; panel = 'connect-nas'; selected = null; }} ondocker={(id) => { dockerFor = id; panel = 'connect-docker'; selected = null; }} designExists={home.design?.exists} tailscale={home.remote?.at_home[selected]}
                     doors={home.public?.doors.filter((x) => x.target?.id === selected) ?? []}
                     ontailscale={() => { panel = 'connect-tailscale'; selected = null; }} onchange={load} />
        {:else}
          {#if home.design?.exists}
            {@const n = home.design.findings.length}
            <button class="design card" class:clean={!n} onclick={() => openStep('design')}>
              <span class="title">{n ? `${n} ${n === 1 ? 'difference' : 'differences'} from your design` : '✓ Matches your design'}</span>
              <span class="small muted">{n ? 'Missing, new or moved devices, public addresses and broken rules' : `Design version ${home.design.version}`} ›</span>
            </button>
          {/if}
          <h3>What we noticed</h3>
          <div class="list">
            {#each allNoticed ? home.insights : home.insights.slice(0, 5) as i (i.rule)}
              <button class="insight card {i.level}" class:on={focus === i} onclick={() => toggleInsight(i)}>
                <span class="dot"></span>
                <span class="body">
                  <span class="title">{i.title}</span>
                  <span class="small muted">{i.explanation}</span>
                </span>
              </button>
              {#if i.dismiss && focus?.rule === i.rule}<button class="ghost small hide" onclick={() => hide(i)}>I've checked this, hide it</button>{/if}
            {:else}
              <p class="muted">Nothing worth your attention right now.</p>
            {/each}
          </div>
          {#if home.insights.length > 5}<button class="ghost small hide" onclick={() => (allNoticed = !allNoticed)}>{allNoticed ? 'Show fewer' : `Show ${home.insights.length - 5} more`}</button>{/if}
          {#if home.dismissed}<button class="ghost small hide" onclick={unhide}>Show what I've hidden</button>{/if}

          <h3>Next steps</h3>
          <div class="list">
            {#each home.next_steps as s (s.id)}
              <button class="step card" class:soon={!s.available} disabled={!s.available}
                      onclick={() => openStep(s.id)}>
                <div class="row"><span class="title grow">{s.title}</span><span class="small muted">{s.minutes} min</span></div>
                <div class="small muted">{s.value}</div>
                {#if !s.available}<span class="soon-tag">Soon</span>{/if}
              </button>
            {/each}
          </div>
        {/if}
      </section>
    </main>
  {/if}
</div>

{#if drawing}
  <DesignBoard onclose={() => { drawing = false; load(); }} onsaved={() => { drawing = false; panel = 'design'; selected = null; load(); }} />
{/if}

<style>
  .app { height: 100%; display: flex; flex-direction: column; }
  header { padding: 10px var(--s4); border-bottom: 1px solid var(--line); background: var(--surface); gap: var(--s3); }
  .logo { width: 26px; height: 26px; }
  .brand { font-size: 15px; letter-spacing: -0.01em; }
  .account { position: relative; }
  .avatar { width: 32px; height: 32px; border-radius: 50%; padding: 0; background: var(--accent-soft); color: var(--accent);
            border: 0; font-weight: 700; }
  .avatar { position: relative; }
  .update { position: absolute; top: -1px; right: -1px; width: 10px; height: 10px; border-radius: 50%;
            background: var(--accent); border: 2px solid var(--surface); }
  .menu { position: absolute; right: 0; top: 40px; z-index: 10; min-width: 200px; padding: var(--s3) var(--s4);
          box-shadow: var(--shadow-pop); }
  .menu .who { font-weight: 600; margin-bottom: 6px; }
  .menu button { padding-left: 0; display: block; }
  .soon-tag { align-self: flex-start; margin-top: 6px; font-size: 11px; font-weight: 600; padding: 1px 8px;
              border-radius: 999px; background: var(--sidebar); color: var(--text-2); }
  .center { flex: 1; display: grid; place-items: center; align-content: center; gap: 8px; text-align: center; padding: var(--s4); }
  .first h1 { margin-top: 16px; }
  .pulse { width: 56px; height: 56px; border-radius: 50%; background: var(--accent); justify-self: center;
           animation: pulse 1.6s ease-in-out infinite; }
  @keyframes pulse { 0%, 100% { transform: scale(0.8); opacity: 0.5; } 50% { transform: scale(1); opacity: 1; } }
  main { flex: 1; min-height: 0; display: grid; grid-template-columns: 1fr 360px; gap: var(--s4); padding: var(--s4); }
  .mapcol { display: flex; flex-direction: column; min-height: 0; gap: var(--s3); }
  .summary { display: flex; align-items: center; gap: var(--s3); padding: 0 var(--s1); }
  .mapbox { flex: 1; min-height: 360px; padding: 0; overflow: hidden; }
  .side { min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: var(--s3); }
  .side h3 { margin-top: var(--s2); }
  .list { display: flex; flex-direction: column; gap: var(--s2); }
  .insight { display: flex; gap: 12px; text-align: left; padding: 14px 16px; border: 1px solid transparent; width: 100%; }
  .insight.on { border-color: var(--warn); }
  .insight .body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .title { font-weight: 600; }
  .dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 6px; flex: none; background: var(--text-3); }
  .insight.worth_a_look .dot { background: var(--warn); }
  .insight.action .dot { background: var(--negative); }
  .step { padding: 14px 16px; display: flex; flex-direction: column; gap: 2px; text-align: left; width: 100%;
          border: 1px solid transparent; }
  .step:not(:disabled):hover { box-shadow: var(--shadow-pop); border-color: var(--accent); }
  .step:disabled { cursor: default; color: inherit; }
  .step .row { width: 100%; }
  .insight:hover { box-shadow: var(--shadow-pop); }
  .design { display: flex; flex-direction: column; gap: 2px; text-align: left; padding: 14px 16px; width: 100%;
            border: 1px solid transparent; border-left: 3px solid var(--warn); }
  .design.clean { border-left-color: var(--positive); }
  .design:hover { box-shadow: var(--shadow-pop); }
  .drawn { overflow-y: auto; }
  .drawn .edit { margin-top: var(--s4); }
  .drawn .back { margin: -8px 0 8px -12px; }
  .hide { align-self: flex-start; padding: 2px 4px; }
  .step.soon { opacity: 0.85; }
  @media (min-width: 901px) {
    main.slim { grid-template-columns: 1fr; position: relative; }
    main.slim .side { display: none; }
    main.slim .side.needed { display: flex; position: absolute; top: var(--s4); right: var(--s4); bottom: var(--s4); width: 360px; z-index: 5;
                             border-radius: var(--r-lg); box-shadow: var(--shadow-pop); }
  }
  @media (max-width: 900px) {
    .wide-only { display: none; }
    .summary { flex-wrap: wrap; }
    .summary > .grow { flex: 1 1 60%; }
    main { display: flex; flex-direction: column; overflow-y: auto; }
    .mapcol { flex: none; }
    .mapbox { flex: none; height: 65vh; min-height: 0; }
    .side { flex: none; overflow: visible; }
  }
</style>
