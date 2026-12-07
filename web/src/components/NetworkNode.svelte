<script>
  import { Handle, Position } from '@xyflow/svelte';
  let { data } = $props();
</script>

<div class="net" class:dim={data.dim} class:remote={data.remote} class:wifi={data.wifi}>
  <Handle type="target" id="top" position={Position.Top} isConnectable={false} />
  <Handle type="source" id="left" position={Position.Left} isConnectable={false} />
  <Handle type="source" id="right" position={Position.Right} isConnectable={false} />
  <Handle type="source" id="bottom" position={Position.Bottom} isConnectable={false} />
  <div class="head"><span class="title" title={data.wifi ? "No cable to a switch, so probably on this Wi-Fi" : undefined}>{#if data.wifi}<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19h.01M8.5 15.5a5 5 0 0 1 7 0M5.5 12a9.5 9.5 0 0 1 13 0M2.5 8.5a14 14 0 0 1 19 0" /></svg>{/if}{data.name}</span><span class="count">{data.count} {(data.unit ?? ['device', 'devices'])[data.count === 1 ? 0 : 1]}</span></div>
</div>

<style>
  .net {
    width: 100%; height: 100%; border-radius: var(--r-lg); background: var(--accent-soft);
    border: 1px solid color-mix(in srgb, var(--accent) 25%, transparent);
  }
  .net.remote { background: var(--surface-2); border: 1.5px dashed var(--text-3); }
  .net.remote .title { color: var(--text-2); }
  .net.wifi { border: 1.5px dashed var(--accent); border-radius: 28px; background: color-mix(in srgb, var(--surface) 55%, transparent); }
  .title svg { width: 15px; height: 15px; margin-right: 6px; vertical-align: -3px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; }
  .net.dim { opacity: 0.85; }
  .head { display: flex; justify-content: space-between; align-items: baseline; padding: 10px 20px 0; }
  .title { font-size: 12px; font-weight: 600; color: var(--accent); text-transform: uppercase; letter-spacing: 0.04em; }
  .count { font-size: 12px; color: var(--text-2); }
</style>
