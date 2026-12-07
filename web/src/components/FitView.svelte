<script>
  // Inside the map: show all of it again when the space it has changes on purpose.
  import { useSvelteFlow } from '@xyflow/svelte';
  let { when } = $props();
  const flow = useSvelteFlow();
  let before;
  $effect(() => {
    const now = when;
    if (before !== undefined && now !== before) setTimeout(() => flow.fitView({ duration: 250 }), 80);
    before = now;
  });
</script>
