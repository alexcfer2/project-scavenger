<script>
  let { data } = $props();
</script>

<div class="section" class:dim={data.dim}>{data.title} <span>{data.count}</span></div>

<style>
  .section { font-size: 11px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase;
             color: var(--text-2); white-space: nowrap; pointer-events: none; }
  .section span { color: var(--text-3); margin-left: 4px; }
  .dim { opacity: 0.6; }
</style>
