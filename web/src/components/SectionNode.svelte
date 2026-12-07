<script>
  let { data } = $props();
</script>

{#if data.frame}
  <div class="frame" style="width:{data.frame.width}px;height:{data.frame.height}px"></div>
{:else}
  <div class="section" class:dim={data.dim}>{data.title} <span>{data.count}</span></div>
{/if}

<style>
  .section { font-size: 11px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase;
             color: var(--text-2); white-space: nowrap; pointer-events: none; }
  .section span { color: var(--text-3); margin-left: 4px; }
  .dim { opacity: 0.6; }
  .frame { border: 1px solid color-mix(in srgb, var(--accent) 30%, transparent); border-radius: var(--r-lg);
           background: color-mix(in srgb, var(--surface) 45%, transparent); }
</style>
