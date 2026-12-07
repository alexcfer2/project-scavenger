<script>
  // Inside the map. With the side panel hidden, fill the width and start at the top (drag for the rest);
  // when it comes back, show the whole map again.
  import { onMount } from 'svelte';
  import { useSvelteFlow } from '@xyflow/svelte';
  let { wide, box } = $props();
  const flow = useSvelteFlow();
  const EDGE = 16;

  function fill(duration) {
    const b = flow.getNodesBounds(flow.getNodes());
    if (!box || !b.width) return;
    const zoom = Math.min(1.6, (box.clientWidth - 2 * EDGE) / b.width);
    const spare = box.clientHeight - b.height * zoom;
    flow.setViewport({ x: (box.clientWidth - b.width * zoom) / 2 - b.x * zoom, y: Math.max(EDGE, spare / 2) - b.y * zoom, zoom }, { duration });
  }
  let before;
  $effect(() => {
    const now = wide;
    if (before !== undefined && now !== before) setTimeout(() => (now ? fill(250) : flow.fitView({ duration: 250 })), 120);
    before = now;
  });
  onMount(() => { if (wide) setTimeout(() => fill(0), 250); });
</script>
