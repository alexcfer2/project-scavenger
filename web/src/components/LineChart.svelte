<script>
  // One measure over time. points: [{ t: seconds, v: number|null, lost?: percent }], oldest first.
  // A gap in the line is a time with no answer or no check. Lost pings get their own marks underneath.
  let { points, label, format, step } = $props();
  let width = $state(300);
  let at = $state(null);
  const H = 96;
  const LEFT = 4;
  const TOP = 8;

  const values = $derived(points.map((p) => p.v).filter((v) => v != null).sort((a, b) => a - b));
  // One freak value shouldn't flatten everything else: the scale follows the busiest 98%.
  const top = $derived.by(() => {
    const p98 = values[Math.floor((values.length - 1) * 0.98)] ?? 1;
    const unit = 10 ** Math.floor(Math.log10(Math.max(p98, 0.1)));
    return [1, 2, 5, 10].map((k) => k * unit).find((k) => k >= p98 * 1.05) ?? p98 * 1.2;
  });
  const from = $derived(points[0]?.t ?? 0);
  const span = $derived(Math.max((points.at(-1)?.t ?? 1) - from, 1));
  const x = (t) => LEFT + ((t - from) / span) * (width - 2 * LEFT);
  const y = (v) => TOP + (1 - Math.min(v, top) / top) * (H - TOP);
  const path = $derived.by(() => {
    let d = '';
    let last = null;
    for (const p of points) {
      if (p.v == null) { last = null; continue; }
      d += `${last && p.t - last.t <= step * 2.5 ? 'L' : 'M'}${x(p.t).toFixed(1)} ${y(p.v).toFixed(1)}`;
      last = p;
    }
    return d;
  });
  const losses = $derived(points.filter((p) => p.lost > 0));
  const when = (t) => new Date(t * 1000).toLocaleString([], span < 90000 ? { hour: '2-digit', minute: '2-digit' } : { weekday: 'short', day: 'numeric', month: 'short', ...(span < 700000 ? { hour: '2-digit', minute: '2-digit' } : {}) });
  const middle = $derived(values[Math.floor(values.length / 2)]);

  function find(e) {
    const box = e.currentTarget.getBoundingClientRect();
    const t = from + ((e.clientX - box.left - LEFT) / (width - 2 * LEFT)) * span;
    at = points.reduce((a, b) => (Math.abs(b.t - t) < Math.abs(a.t - t) ? b : a));
  }
</script>

<figure bind:clientWidth={width} aria-label={`${label}. Usually ${middle == null ? 'no answer' : format(middle)}, highest ${values.length ? format(values.at(-1)) : 'none'}.`}>
  <div class="row small top"><span class="grow muted">{label}</span><span class="faint">{format(top)}</span></div>
  <div class="plot" role="presentation" onpointermove={find} onpointerdown={find} onpointerleave={() => (at = null)}>
    <svg {width} height={H + 14} aria-hidden="true">
      {#each [0, 0.5, 1] as g (g)}<line x1="0" x2={width} y1={y(top * g)} y2={y(top * g)} class="grid" />{/each}
      <path d={path} class="line" />
      {#each points as p, i (p.t)}{#if p.v != null && points[i - 1]?.v == null && points[i + 1]?.v == null}<circle cx={x(p.t)} cy={y(p.v)} r="2" class="dot" />{/if}{/each}
      {#each losses as p (p.t)}<rect x={x(p.t) - 1.5} y={H + 5} width="3" height="7" rx="1" class="lost" />{/each}
      {#if at}
        <line x1={x(at.t)} x2={x(at.t)} y1={TOP} y2={H} class="cross" />
        {#if at.v != null}<circle cx={x(at.t)} cy={y(at.v)} r="5" class="dot ring" />{/if}
      {/if}
    </svg>
    {#if at}
      <div class="tip" style="left:{Math.min(Math.max(x(at.t), 60), width - 60)}px">
        <b>{at.v == null ? 'No answer' : format(at.v)}</b>{#if at.v != null && at.lost > 0}<span> · {Math.round(at.lost)}% lost</span>{/if}<br /><span class="muted">{when(at.t)}</span>
      </div>
    {/if}
  </div>
  <div class="row small faint ends"><span class="grow">{points.length ? when(from) : ''}</span>{#if losses.length}<span><i class="key"></i> lost pings</span>{/if}<span class="grow end">{points.length > 1 ? when(points.at(-1).t) : ''}</span></div>
</figure>

<style>
  figure { margin: 0; min-width: 0; }
  .top { margin-bottom: 2px; }
  .plot { position: relative; touch-action: pan-y; }
  svg { display: block; }
  .grid { stroke: var(--line); stroke-width: 1; }
  .line { fill: none; stroke: var(--chart-1); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
  .dot { fill: var(--chart-1); }
  .ring { stroke: var(--surface); stroke-width: 2; }
  .cross { stroke: var(--text-3); stroke-width: 1; }
  .lost { fill: var(--negative); }
  .key { display: inline-block; width: 3px; height: 8px; border-radius: 1px; background: var(--negative); }
  .ends { gap: 8px; }
  .end { text-align: right; }
  .tip { position: absolute; bottom: 100%; transform: translateX(-50%); background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-sm);
         box-shadow: var(--shadow-pop); padding: 4px 8px; font-size: 12px; white-space: nowrap; pointer-events: none; z-index: 3; }
</style>
