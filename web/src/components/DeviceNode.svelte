<script>
  import { Handle, Position } from '@xyflow/svelte';
  import { ago, iconPath, label } from '../lib/devices.js';
  let { data } = $props();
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
    {:else if data.remote}
      <div class="kind">{data.maybe.length ? 'Same as one at home?' : data.online ? `${label(data.category)} · online` : data.last_seen ? `Last seen ${ago(data.last_seen)}` : 'Offline'}</div>
    {:else if !internet}<div class="kind">{data.product && data.product.toLowerCase() !== data.name.toLowerCase() ? data.product : label(data.category)}{data.host ? ` · ${data.host.kind ?? 'VM'}${data.nested ? '' : ` on ${data.host.name}`}` : ''}{data.presence === 'stale' ? ' · not seen lately' : ''}</div>{/if}
  </div>
  {#if data.isPublic}<span class="ts public" title="Reachable from the internet">Public</span>{/if}
  {#if data.tailscale}<span class="ts" title="Also on Tailscale">TS</span>{/if}
  <Handle type="source" position={Position.Bottom} isConnectable={false} />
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
