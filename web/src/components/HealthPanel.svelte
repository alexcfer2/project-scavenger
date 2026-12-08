<script>
  // Network health: how everything answers, and how fast it is.
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  import DevicePicker from './DevicePicker.svelte';
  import { mbits, me, millis, testSpeed } from '../lib/speed.js';
  import LineChart from './LineChart.svelte';
  let { h, nodes, onclose, onopen, onchange } = $props();

  let busy = $state('');
  let error = $state('');
  let doing = $state('');
  let live = $state(0);
  let all = $state(false);

  const named = $derived(nodes.filter((n) => h?.devices[n.id]).map((n) => ({ ...n, h: h.devices[n.id] })));
  const trouble = $derived(named.filter((n) => n.h.state !== 'good').sort((a, b) => b.h.loss - a.h.loss));
  const sorted = $derived([...named].sort((a, b) => (b.h.ms ?? -1) - (a.h.ms ?? -1)));
  const night = $derived([...(h?.internet ?? [])].reverse().map((t) => ({ t: new Date(t.at).getTime() / 1000, v: t.down })));
  const says = (x) => (x.state === 'off' ? `Stopped answering ${ago(x.last_ok)}` : x.why === 'dropping' ? `Missing ${Math.round(x.loss)}% of pings` : x.why ? `Slower than usual: ${millis(x.ms)}` : millis(x.ms));

  async function run(what, fn) {
    busy = what;
    error = '';
    try { onchange(await fn()); } catch (e) { error = e.message; }
    busy = '';
  }
  const set = (body) => run('set', () => api('/health', { method: 'PATCH', body: { ...body, offset: -new Date().getTimezoneOffset() } }));
  const test = () => run('device', () => testSpeed((w, m) => { doing = w; live = m; }));
  const internet = () => run('internet', () => api('/speed/internet', { method: 'POST' }));
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Network health</h2>
  {#if error}<p class="error">{error}</p>{/if}
  {#if !h}
    <p class="muted">Loading…</p>
  {:else}
    <h3>Connections</h3>
    {#if !h.ping}
      <p class="muted small">See which devices respond slowly, drop out or stop answering. Scavenger sends each one three small pings about every five minutes, never all at once.</p>
      <p class="muted small">Pings to your other networks pass through your router. If it has an intrusion detector, it will see them.</p>
      <button class="primary wide" onclick={() => set({ ping: true })} disabled={!!busy}>Start tracking</button>
    {:else}
      {#if h.error}<p class="small warn">{h.error}</p>{/if}
      {#if !named.length}
        <p class="muted small">Tracking has started. First results in a few minutes.</p>
      {:else}
        <div class="row stats">
          <div><div class="stat">{named.length - trouble.length}</div><div class="small muted">good</div></div>
          <div><div class="stat" class:warn={trouble.length}>{trouble.length}</div><div class="small muted">{trouble.length === 1 ? 'needs' : 'need'} a look</div></div>
        </div>
        {#each trouble as n (n.id)}
          <button class="item" onclick={() => onopen(n.id)}><span class="grow">{n.name}<br /><span class="small" class:warn={n.h.state !== 'off'} class:muted={n.h.state === 'off'}>{says(n.h)}</span></span>›</button>
        {/each}
        <button class="ghost left small" onclick={() => (all = !all)}>{all ? 'Hide the full list' : `All ${named.length} devices`}</button>
        {#if all}
          <table><tbody>{#each sorted as n (n.id)}<tr><td><button class="ghost link" onclick={() => onopen(n.id)}>{n.name}</button></td><td class="r">{n.h.state === 'off' ? 'Off' : millis(n.h.ms)}</td><td class="r">{n.h.state === 'off' ? '' : `${Math.round(n.h.loss)}% lost`}</td></tr>{/each}</tbody></table>
        {/if}
      {/if}
      <p class="small faint">Devices that ignore pings aren't listed. Phones and battery devices sleep, so they often look slow or off.</p>
      <button class="ghost left small" onclick={() => set({ ping: false })} disabled={!!busy}>Stop tracking</button>
    {/if}

    <h3>Speed of this device</h3>
    <p class="muted small">How fast the device you're holding talks to Scavenger, through your own Wi-Fi and cables. Open Scavenger on another device to test that one.</p>
    {#if busy === 'device'}
      <div class="stat">{live ? mbits(live) : '…'}</div><div class="small muted">{doing} Keep this page open.</div>
    {:else}
      <button class="wide" onclick={test} disabled={!!busy}>Test this device</button>
    {/if}
    {#if h.tests[0] && !h.tests[0].device}
      <div class="ask">
        <b>Which device was that?</b>
        {#if h.tests[0].via_router}<p class="small muted">It reached Scavenger through your router's own address, so Scavenger can't tell. If this device is on Tailscale or another VPN, switch that off and test again: you may have measured the VPN.</p>{/if}
        <DevicePicker {nodes} value={undefined} none="Not listed" disabled={!!busy} label="The device tested" onpick={(id) => id && run('who', () => { me(id); return api(`/speed/${h.tests[0].id}`, { method: 'PATCH', body: { entity_id: id } }); })} />
      </div>
    {/if}
    {#if h.tests.length}
      <table><thead><tr><th>Device</th><th class="r">Down</th><th class="r">Up</th></tr></thead>
        <tbody>{#each h.tests.slice(0, 8) as t (t.id)}<tr><td>{t.device?.name ?? 'Unknown device'}<br /><span class="small faint">{ago(t.at)}</span></td><td class="r">{mbits(t.down)}</td><td class="r">{mbits(t.up)}</td></tr>{/each}</tbody></table>
    {/if}

    <h3>Internet speed</h3>
    {#if h.internet.length}
      {@const t = h.internet[0]}
      <div class="row stats">
        <div><div class="stat">{mbits(t.down)}</div><div class="small muted">down</div></div>
        <div><div class="stat">{mbits(t.up)}</div><div class="small muted">up</div></div>
      </div>
      <p class="small faint">{ago(t.at)}, from where Scavenger runs</p>
      {#if night.length > 2}<LineChart points={night} label="Download" format={mbits} step={1e9} />{/if}
    {/if}
    <button class="wide" onclick={internet} disabled={!!busy || h.testing}>{busy === 'internet' || h.testing ? 'Testing… about 15 seconds' : 'Test the internet'}</button>
    <label class="check"><input type="checkbox" checked={h.daily} disabled={!!busy} onchange={(e) => set({ daily: e.currentTarget.checked })} /> Test every night, and keep a history</label>
    <p class="small faint">Uses Cloudflare's speed test, which sees your internet address. Each test uses up to 400 MB.</p>
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h3 { margin: var(--s5) 0 var(--s2); }
  p { margin: 4px 0 8px; }
  .wide { width: 100%; padding: 10px; }
  .stats { gap: 28px; margin: 4px 0 10px; }
  .stat { font-size: 24px; font-weight: 700; letter-spacing: -0.02em; white-space: nowrap; }
  .warn { color: var(--warn); font-weight: 600; }
  .item { display: flex; align-items: center; width: 100%; text-align: left; margin-bottom: 6px; }
  .left, .link { padding-left: 0; text-align: left; }
  .link { padding-top: 0; padding-bottom: 0; }
  .ask { border: 1px solid var(--warn); border-radius: var(--r); padding: 10px 12px; margin-top: 10px; }
  table { margin: 8px 0; }
  .check { display: flex; gap: 8px; align-items: center; font-size: 14px; font-weight: 400; color: var(--text); margin: 10px 0 4px; }
  .check input { width: auto; }
</style>
