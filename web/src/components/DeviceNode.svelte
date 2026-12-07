<script>
  import { Handle, Position, useUpdateNodeInternals } from '@xyflow/svelte';
  import { millis } from '../lib/speed.js';
  import { ago, iconPath, label } from '../lib/devices.js';
  let { id, data } = $props();
  const refresh = useUpdateNodeInternals();
  const shape = $derived((data.jacks ?? []).map((j) => j.side + j.key).join());
  let drawn = null;
  $effect(() => { // ports came or went: lines need to find them again (not at first: that would fit the view to one card)
    if (drawn !== null && shape !== drawn) refresh(id);
    drawn = shape;
  });
  const internet = $derived(data.kind === 'internet');
</script>

<div class="node" class:unknown={data.category === 'unknown'} class:stale={data.presence === 'stale'}
     class:highlight={data.highlight} class:dim={data.dim} class:selected={data.selected} class:internet>
  <Handle type="target" id="top" position={Position.Top} isConnectable={false} />
  <Handle type="target" id="left" position={Position.Left} isConnectable={false} />
  <Handle type="target" id="right" position={Position.Right} isConnectable={false} />
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d={iconPath(data.category)} /></svg>
  <div class="text">
    <div class="name" title={data.name}>{data.name}</div>
    {#if internet && data.sub}<div class="kind" class:warn={data.warn}>{data.sub}</div>{/if}
    {#if data.door}
      <div class="kind" class:caution={data.doorWarn}>{data.door}</div>
    {:else if data.vpn}
      <div class="kind">{data.online ? 'Connected' : data.last_seen ? `Last seen ${ago(data.last_seen)}` : 'Never connected'}</div>
    {:else if data.remote}
      <div class="kind">{data.maybe.length ? 'Same as one at home?' : data.online ? `${label(data.category)} · online` : data.last_seen ? `Last seen ${ago(data.last_seen)}` : 'Offline'}</div>
    {:else if !internet}<div class="kind">{#if data.health}{@const h = data.health}<span class="ms {h.state}">{#if h.state === 'good'}<i></i>{/if}{h.state === 'off' ? 'Not answering' : `${millis(h.ms)}${h.loss >= 1 ? `, ${Math.round(h.loss)}% lost` : ''}`}</span>{' · '}{/if}{data.product && data.product.toLowerCase() !== data.name.toLowerCase() ? data.product : label(data.category)}{data.host ? ` · ${data.host.kind ?? 'VM'}${data.nested ? '' : ` on ${data.host.name}`}` : ''}{data.apps ? ` · ${data.apps} ${data.apps === 1 ? 'app' : 'apps'}` : ''}{data.presence === 'stale' ? ' · not seen lately' : ''}</div>{/if}
  </div>
  <Handle type="source" position={Position.Bottom} isConnectable={false} />
  {#if data.jacks}
    {#each ['top', 'bottom'] as side (side)}
      <div class="jacks {side}">
        {#each data.jacks.filter((j) => j.side === side) as j (j.key)}
          <span class="jack" class:used={j.used} class:slow={j.slow} class:wide={j.wide} title={j.title}>{j.label}
            <Handle type={side === 'top' ? 'target' : 'source'} id={`j-${j.key}`} position={side === 'top' ? Position.Top : Position.Bottom} isConnectable={false} />
          </span>
        {/each}
        {#if side === 'bottom' && data.freeJacks}<span class="jack wide" title={`${data.freeJacks} more ports, empty`}>+{data.freeJacks}</span>{/if}
      </div>
    {/each}
  {/if}
  {#if data.health && data.health.state !== 'good'}<span class="pulse {data.health.state}" title={{ good: 'Good', fair: 'Fair', poor: 'Poor', off: 'Not answering' }[data.health.state]}>{{ good: '✓', fair: '!', poor: '!', off: '–' }[data.health.state]}</span>{/if}
  {#if data.isPublic}<span class="ts public" title="Reachable from the internet">Public</span>{/if}
  {#if data.tailscale}<span class="ts" title="Also on Tailscale">TS</span>{/if}
</div>

<style>
  .node {
    width: 196px; height: 60px; display: flex; align-items: center; gap: 10px; padding: 0 12px;
    background: var(--surface); border: 1px solid var(--line); border-radius: var(--r); box-shadow: var(--shadow);
    cursor: pointer; transition: opacity 0.15s, box-shadow 0.15s;
  }
  .node.internet { cursor: default; background: var(--surface-2); }
  .node.unknown { border-style: dashed; }
  .node.unknown svg, .node.stale svg { stroke: var(--text-3); }
  .node.stale { opacity: 0.7; }
  .node.dim { opacity: 0.35; }
  .node.highlight { border-color: var(--warn); box-shadow: 0 0 0 3px var(--warn-soft), var(--shadow); }
  .node.selected { border-color: var(--accent); box-shadow: var(--focus), var(--shadow-pop); }
  .node:not(.internet):hover { box-shadow: var(--shadow-pop); }
  svg { width: 24px; height: 24px; flex: none; fill: none; stroke: var(--accent); stroke-width: 1.6;
        stroke-linecap: round; stroke-linejoin: round; }
  .node { position: relative; }
  .jacks { position: absolute; left: 4px; right: 4px; display: flex; justify-content: center; gap: 3px; }
  .jacks.top { top: -8px; }
  .jacks.bottom { bottom: -8px; }
  .jack { position: relative; min-width: 14px; height: 14px; padding: 0 2px; border-radius: 3px; font-size: 9px; line-height: 12px; text-align: center;
          background: var(--surface); border: 1px solid var(--text-3); color: var(--text-3); white-space: nowrap; box-sizing: border-box; }
  .jack.wide { padding: 0 4px; min-width: 0; overflow: hidden; }
  .jack.used { background: var(--accent); border-color: var(--accent); color: var(--surface); font-weight: 600; }
  .jack.slow { background: var(--warn); border-color: var(--warn); }
  .ms { color: var(--text); font-variant-numeric: tabular-nums; }
  .ms.fair, .ms.poor { color: var(--warn); font-weight: 600; }
  .ms.off { color: var(--text-3); }
  .ms i { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--positive); margin-right: 4px; vertical-align: 1px; }
  .pulse { flex: none; width: 18px; height: 18px; border-radius: 50%; font-size: 11px; font-weight: 700; line-height: 18px; text-align: center; color: var(--surface); background: var(--positive); }
  .pulse.fair { background: var(--warn); }
  .pulse.poor { background: var(--negative); }
  .pulse.off { background: var(--text-3); }
  .text { min-width: 0; flex: 1; }
  .ts { flex: none; font-size: 10px; font-weight: 700; padding: 1px 5px; border-radius: 999px; background: var(--sidebar);
        color: var(--text-2); }
  .name { font-weight: 600; font-size: 14px; letter-spacing: -0.01em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .ts.public { background: var(--warn-soft); color: var(--warn); }
  .kind.warn { color: var(--negative); font-weight: 600; }
  .kind { font-size: 12px; color: var(--text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .kind.caution { color: var(--warn); }
  :global(.svelte-flow__handle) { opacity: 0; pointer-events: none; }
</style>
