<script>
  // How many ports a switch has, and what's in each one.
  import { speed } from '../lib/layout.js';
  import { COUNTS, SPEEDS, pluggable } from '../lib/ports.js';
  let { id, value, things, measured = () => null, busy = false, onchange } = $props();

  const options = $derived(pluggable(things, id, value));
  const counts = $derived([...new Set([...COUNTS, value.count])].filter((c) => c >= value.highest).sort((a, b) => a - b));
  const rows = $derived(Array.from({ length: value.count }, (_, i) => String(i + 1)));
  const send = (patch) => onchange?.({ count: value.count, ports: { ...value.ports }, speeds: { ...value.speeds }, ...patch });
  function plug(p, e) {
    const ports = { ...value.ports };
    const speeds = { ...value.speeds };
    delete speeds[p];
    if (e) ports[p] = e; else delete ports[p];
    send({ ports, speeds });
  }
  function pace(p, m) {
    const speeds = { ...value.speeds };
    if (m) speeds[p] = m; else delete speeds[p];
    send({ speeds });
  }
  const free = (p, e) => value.ports[p] === e || !Object.values(value.ports).includes(e);
</script>

<div class="switch">
  <label class="line">How many ports?
    <select value={value.count} disabled={busy} onchange={(e) => send({ count: +e.currentTarget.value })}>{#each counts as c (c)}<option value={c}>{c}</option>{/each}</select>
  </label>
  <div class="lbl">What's in each port?</div>
  {#each rows as p (p)}
    {@const on = value.ports[p]}
    {@const known = on ? measured(on) : null}
    <div class="port">
      <span class="pn">{p}</span>
      <select class="what" value={on ?? ''} disabled={busy} aria-label={`Port ${p}`} onchange={(e) => plug(p, e.currentTarget.value)}>
        <option value="">Empty</option>
        {#each options.filter((o) => free(p, o.id)) as o (o.id)}<option value={o.id}>{o.name}</option>{/each}
      </select>
      {#if known}<span class="known small" class:slow={known < 1000} title="Reported by the device itself">{speed(known)}</span>
      {:else if on}
        <select class="pace" value={value.speeds[p] ?? 0} disabled={busy} aria-label={`Speed of port ${p}`} onchange={(e) => pace(p, +e.currentTarget.value)}>
          <option value={0}>Speed?</option>
          {#each [...new Set([...SPEEDS, value.speeds[p]].filter(Boolean))] as m (m)}<option value={m}>{speed(m)}</option>{/each}
        </select>
      {/if}
    </div>
  {/each}
</div>

<style>
  .switch { display: flex; flex-direction: column; gap: 6px; }
  .line { display: flex; align-items: center; justify-content: space-between; margin: 0; }
  .line select { width: auto; }
  .lbl { font-size: 12px; font-weight: 600; color: var(--text-2); margin-top: 4px; }
  .port { display: flex; gap: 6px; align-items: center; }
  .pn { width: 18px; flex: none; color: var(--text-2); font-variant-numeric: tabular-nums; }
  .what { flex: 1; }
  .pace, .known { width: 100px; flex: none; }
  .pace { padding-left: 6px; padding-right: 2px; }
  .known { color: var(--text-2); }
  .known.slow { color: var(--warn); font-weight: 600; }
</style>
