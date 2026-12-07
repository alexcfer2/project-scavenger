<script>
  import { getContext } from 'svelte';
  import { Handle, Position } from '@xyflow/svelte';
  import { iconPath, label } from '../lib/devices.js';
  let { id, data } = $props();
  const ui = getContext('board');
  const sub = $derived(id === 'internet' ? '' : data.status === 'plan' ? 'Planned'
    : data.host ? `${data.host.kind ?? 'VM'} on ${data.host.name}` : data.presence === 'absent' ? 'Not seen lately' : label(data.category));
</script>

<div class="node" class:new={data.new} class:plan={data.status === 'plan'} class:selected={ui.selected === id} class:from={ui.from === id || ui.join === id} class:target={ui.from && ui.from !== id}>
  {#each ['Top', 'Right', 'Bottom', 'Left'] as p (p)}<Handle type="source" id={p.toLowerCase()} position={Position[p]} />{/each}
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d={iconPath(data.category)} /></svg>
  <div class="text">
    {#if ui.join === id}<div class="kind">Drop to connect</div>{/if}
    <div class="name" title={data.name}>{data.name}</div>
    {#if sub && ui.join !== id}<div class="kind">{sub}</div>{/if}
  </div>
</div>

<style>
  .node { width: 100%; height: 100%; display: flex; align-items: center; gap: 10px; padding: 0 12px; background: var(--surface);
          border: 1px solid var(--line); border-radius: var(--r); box-shadow: var(--shadow); cursor: grab; }
  .node.new { border-color: var(--accent); }
  .node.plan { border-style: dashed; }
  .node.selected, .node.from { border-color: var(--accent); box-shadow: var(--focus), var(--shadow-pop); }
  .node.target { cursor: crosshair; }
  svg { width: 24px; height: 24px; flex: none; fill: none; stroke: var(--accent); stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
  .text { min-width: 0; flex: 1; }
  .name { font-weight: 600; font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .kind { font-size: 12px; color: var(--text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
