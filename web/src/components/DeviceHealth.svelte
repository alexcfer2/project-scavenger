<script>
  // How one device has been answering.
  import { api } from '../lib/api.js';
  import { ago } from '../lib/devices.js';
  import { millis } from '../lib/speed.js';
  import LineChart from './LineChart.svelte';
  let { id, health } = $props();
  let hours = $state(24);
  let points = $state(null);
  const STEP = { 24: 900, 168: 3600, 720: 14400 };
  $effect(() => {
    const h = hours;
    const key = id;
    api(`/health/${key}?hours=${h}`).then((r) => { if (h === hours && key === id) points = r.points.map((p) => ({ t: p.t, v: p.ms, lost: p.lost })); }, () => {});
  });
</script>

<h3 class="gh">Connection</h3>
<p class="small" class:caution={health.state !== 'good'}>
  {#if health.state === 'off'}Stopped answering {ago(health.last_ok)}
  {:else}{health.why === 'dropping' ? `Missing ${Math.round(health.loss)}% of pings` : health.why === 'slower than usual' ? `Slower than usual (usually ${millis(health.usual)})` : 'Good'} · {millis(health.ms)}{/if}
</p>
{#if points?.length > 1}
  <LineChart {points} label="Response time" format={millis} step={STEP[hours]} />
{:else if points}<p class="small muted">The graph appears after about half an hour.</p>{/if}
<div class="segmented">
  {#each [[24, 'Day'], [168, 'Week'], [720, 'Month']] as [h, name] (h)}<button class:on={hours === h} onclick={() => (hours = h)}>{name}</button>{/each}
</div>

<style>
  .gh { margin: var(--s5) 0 var(--s2); }
  p { margin: 0 0 8px; }
  .caution { color: var(--warn); font-weight: 600; }
  .segmented { margin-top: 8px; }
  .segmented button { font-size: 12px; padding: 3px 12px; }
</style>
