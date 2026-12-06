<script>
  import { Handle, Position } from '@xyflow/svelte';
  let { data } = $props();
</script>

<div class="net" class:dim={data.dim} class:remote={data.remote}>
  <Handle type="target" id="top" position={Position.Top} isConnectable={false} />
  <Handle type="source" id="left" position={Position.Left} isConnectable={false} />
  <Handle type="source" id="right" position={Position.Right} isConnectable={false} />
  <Handle type="source" id="bottom" position={Position.Bottom} isConnectable={false} />
  <div class="head"><span class="title">{data.name}</span><span class="count">{data.count} {(data.unit ?? ['device', 'devices'])[data.count === 1 ? 0 : 1]}</span></div>
</div>

<style>
  .net {
    width: 100%; height: 100%; border-radius: var(--r-lg); background: var(--accent-soft);
    border: 1px solid color-mix(in srgb, var(--accent) 25%, transparent);
  }
  .net.remote { background: var(--surface-2); border: 1.5px dashed var(--text-3); }
  .net.remote .title { color: var(--text-2); }
  .net.dim { opacity: 0.85; }
  .head { display: flex; justify-content: space-between; align-items: baseline; padding: 10px 20px 0; }
  .title { font-size: 12px; font-weight: 600; color: var(--accent); text-transform: uppercase; letter-spacing: 0.04em; }
  .count { font-size: 12px; color: var(--text-2); }
</style>
