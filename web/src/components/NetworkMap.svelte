<script>
  import { untrack } from 'svelte';
  import { Background, Controls, SvelteFlow } from '@xyflow/svelte';
  import '@xyflow/svelte/dist/style.css';
  import DeviceNode from './DeviceNode.svelte';
  import NetworkNode from './NetworkNode.svelte';
  import SectionNode from './SectionNode.svelte';
  import FitView from './FitView.svelte';
  import { layout } from '../lib/layout.js';

  let { graph, summary, remote = null, open = null, drawn = null, nics = {}, vpn = [], wide = false, highlight = new Set(), selected = null, onselect } = $props();
  let box = $state(null);
  let width = $state(window.innerWidth); // first layout already fits the screen (fitView runs once)
  const nodeTypes = { device: DeviceNode, network: NetworkNode, section: SectionNode };

  // Phones: a whole tall map shrunk to fit is unreadable, so start at the top, as wide as the screen.
  const phone = window.innerWidth < 700;
  function startAtTop() {
    const { left, span } = untrack(() => layout(graph, summary, { remote, open, drawn, nics, vpn, maxCols: 2 }));
    const zoom = Math.min(1, (window.innerWidth - 56) / span);
    return { x: 12 - left * zoom, y: 12, zoom };
  }
  const initialViewport = phone ? startAtTop() : undefined;

  let nodes = $state.raw([]);
  let edges = $state.raw([]);
  $effect(() => {
    const l = layout(graph, summary, { highlight, selected, remote, open, drawn, nics, vpn, maxCols: width < 700 ? 2 : width < 1100 ? 3 : 5 });
    nodes = l.nodes;
    edges = l.edges;
  });
</script>

<div class="map" bind:clientWidth={width} bind:this={box}>
  <SvelteFlow bind:nodes bind:edges {nodeTypes} fitView={!phone} {initialViewport} colorMode="system" minZoom={0.2} maxZoom={1.6}
              zIndexMode="manual" nodesDraggable={false} nodesConnectable={false} proOptions={{ hideAttribution: true }}
              onnodeclick={({ node }) => node.type === 'device' && node.id !== 'internet' && onselect?.(node.id)}
              onpaneclick={() => onselect?.(null)}>
    <Background gap={24} />
    <Controls showLock={false} />
    {#if !phone}<FitView {wide} {box} />{/if}
  </SvelteFlow>
</div>

<style>
  .map { width: 100%; height: 100%; }
  .map :global(.svelte-flow) { --xy-background-color: var(--bg); --xy-edge-stroke: var(--text-3);
    --xy-controls-button-background-color: var(--surface); --xy-controls-button-color: var(--text);
    --xy-controls-button-border-color: var(--line); --xy-node-border-radius: var(--r); }
  .map :global(.svelte-flow__node) { padding: 0; border: 0; background: none; box-shadow: none; }
  .map :global(.svelte-flow__edge-textbg) { fill: var(--bg); }
  .map :global(.svelte-flow__edge-text) { fill: var(--text-2); font-size: 11px; }
  .map :global(.svelte-flow__edge.remote path) { stroke-dasharray: 5 5; }
  .map :global(.svelte-flow__edge.slow path) { stroke: var(--warn); stroke-width: 2; }
  .map :global(.svelte-flow__edge.slow .svelte-flow__edge-text) { fill: var(--warn); font-weight: 600; }
</style>
