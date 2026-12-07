<script>
  import { getContext } from 'svelte';
  import { Handle, Position } from '@xyflow/svelte';
  let { id, data } = $props();
  const ui = getContext('board');
  const title = $derived([data.name, data.subnet !== data.name ? data.subnet : null, data.vlan ? `VLAN ${data.vlan}` : null].filter(Boolean).join(' · '));
</script>

<div class="net" class:new={data.new} class:over={ui.over === id} class:selected={ui.selected === id || ui.from === id}>
  {#each ['Top', 'Right', 'Bottom', 'Left'] as p (p)}<Handle type="source" id={p.toLowerCase()} position={Position[p]} />{/each}
  <div class="head"><span class="title">{title}</span>{#if data.new}<span class="tag">Planned</span>{/if}</div>
  {#if !data.count}<div class="empty">Drag devices here</div>{/if}
</div>

<style>
  .net { width: 100%; height: 100%; border-radius: var(--r-lg); background: var(--accent-soft); position: relative;
         border: 1.5px solid color-mix(in srgb, var(--accent) 25%, transparent); }
  .net.new { border-style: dashed; border-color: var(--accent); background: color-mix(in srgb, var(--accent-soft) 55%, transparent); }
  .net.over { border-color: var(--accent); box-shadow: var(--focus); }
  .net.selected { border-color: var(--accent); box-shadow: var(--focus); }
  .head { pointer-events: auto; cursor: grab; display: flex; justify-content: space-between; align-items: center; gap: 8px;
          height: 44px; padding: 0 20px; }
  .title { font-size: 12px; font-weight: 600; color: var(--accent); text-transform: uppercase; letter-spacing: 0.04em;
           white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tag { font-size: 11px; color: var(--text-2); }
  .empty { position: absolute; inset: 44px 0 0; display: grid; place-items: center; color: var(--text-2); font-size: 13px; }
</style>
