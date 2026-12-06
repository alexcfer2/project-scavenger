<script>
  import { Handle, Position } from '@xyflow/svelte';
  let { data } = $props();
</script>

<div class="net" class:dim={data.dim}>
  <Handle type="target" position={Position.Top} isConnectable={false} />
  <div class="head"><span class="title">{data.name}</span><span class="count">{data.count} devices</span></div>
</div>

<style>
  .net {
    width: 100%; height: 100%; border-radius: var(--r-lg); background: var(--accent-soft);
    border: 1px solid color-mix(in srgb, var(--accent) 25%, transparent);
  }
  .net.dim { opacity: 0.85; }
  .head { display: flex; justify-content: space-between; align-items: baseline; padding: 10px 20px 0; }
  .title { font-size: 12px; font-weight: 600; color: var(--accent); text-transform: uppercase; letter-spacing: 0.04em; }
  .count { font-size: 12px; color: var(--text-2); }
</style>
