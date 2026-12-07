<script>
  import { SvelteFlowProvider } from '@xyflow/svelte';
  import BoardEditor from './BoardEditor.svelte';
  let { onclose, onsaved } = $props();
</script>

<SvelteFlowProvider><BoardEditor {onclose} {onsaved} /></SvelteFlowProvider>
