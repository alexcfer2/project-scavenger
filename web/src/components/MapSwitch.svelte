<script>
  // A switch's ports, edited straight from the map: each change is saved at once.
  import { onDestroy, untrack } from 'svelte';
  import { api } from '../lib/api.js';
  import { nicSpeed, pending, portsOf } from '../lib/ports.js';
  import SwitchPorts from './SwitchPorts.svelte';
  let { id, home, onchange } = $props();
  let error = $state('');
  const things = $derived([...home.graph.nodes, ...home.drawn.items]);
  const value = $derived(portsOf(home.drawn.links, home.drawn.ports[id], id, new Set(things.map((n) => n.id))));
  const me = $derived(things.find((n) => n.id === id));
  const net = $derived(home.summary.network_details.find((n) => n.scope === (me?.drawn ? me.network : me?.networks?.[0])));
  const measured = (e) => (things.find((n) => n.id === e)?.gateway ? net?.speed_mbit : nicSpeed(home.nics, e));

  // Choices show at once and are saved a moment later, so filling in a whole switch is quick.
  const target = untrack(() => id); // one switch for this panel's whole life
  let draft = $state.raw(null);
  let timer;
  const shown = $derived(draft ?? value);
  function edit(v) {
    draft = { ...v, highest: Math.max(0, ...Object.keys(v.ports).map(Number)) };
    clearTimeout(timer);
    timer = setTimeout(save, 600);
  }
  let saving = null; // one at a time, in order
  async function save() {
    timer = null;
    await saving;
    const v = draft;
    if (!v) return;
    error = '';
    saving = api(`/design/ports/${encodeURIComponent(target)}`, { method: 'PUT', body: { count: v.count, ports: v.ports, speeds: v.speeds } })
      .then(() => onchange?.(), (e) => { error = e.message; });
    await saving;
    if (draft === v) draft = null;
  }
  function flush() {
    if (!timer) return saving;
    clearTimeout(timer);
    return save();
  }
  pending.flush = flush;
  onDestroy(flush);
</script>

<SwitchPorts {id} value={shown} {things} {measured} onchange={edit} />
{#if error}<p class="error">{error}</p>{/if}
