<script>
  // "What is this?" — set a device's name and type. Used for one device (from its panel) or as a guided
  // walk through all unidentified devices (the "Name unknown devices" step).
  import { api } from '../lib/api.js';
  import { CATEGORY, iconPath } from '../lib/devices.js';
  let { ids, onclose, onchange } = $props();

  const CHOICES = ['computer', 'phone', 'tablet', 'tv_media', 'speaker_assistant', 'camera', 'smart_plug_switch',
    'sensor_hub', 'iot_other', 'printer', 'game_console', 'server', 'nas', 'hypervisor', 'router', 'switch',
    'access_point', 'firewall'];

  let index = $state(0);
  let d = $state(null);
  let name = $state('');
  let category = $state(null);
  let busy = $state(false);
  let error = $state('');
  let saved = $state(0);
  const done = $derived(index >= ids.length);
  const guided = $derived(ids.length > 1);

  $effect(() => {
    if (done) return;
    d = null;
    error = '';
    api(`/devices/${ids[index]}`).then((r) => {
      d = r;
      name = r.label ?? '';
      category = r.user_category ?? (r.category !== 'unknown' ? r.category : null);
    }).catch((e) => (error = e.message));
  });

  async function save(e) {
    e?.preventDefault();
    busy = true;
    error = '';
    try {
      await api(`/devices/${ids[index]}`, { method: 'PATCH', body: { name: name.trim(), category: category ?? 'unknown' } });
      saved += 1;
      onchange?.();
      if (guided) index += 1; else onclose?.();
    } catch (err) {
      error = err.message;
    }
    busy = false;
  }
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  {#if done}
    <h2>All done</h2>
    <p class="muted">You named {saved} {saved === 1 ? 'device' : 'devices'}. Scavenger will recognise devices that
      look the same from now on.</p>
    <button class="primary wide" onclick={onclose}>Back to the map</button>
  {:else}
    {#if guided}<div class="small faint">{index + 1} of {ids.length}</div>{/if}
    <h2>What is this?</h2>
    {#if error}<p class="error">{error}</p>{/if}
    {#if !d}
      <p class="muted">Loading…</p>
    {:else}
      <div class="facts small muted">
        {[d.addresses.join(', '), d.maker ? `made by ${d.maker}` : null, d.names.join(', ') || null,
          d.ports.length ? `ports ${d.ports.join(', ')}` : 'no open ports'].filter(Boolean).join(' · ')}
      </div>
      <form class="stack" onsubmit={save}>
        <div>
          <label for="dname">Name</label>
          <input id="dname" bind:value={name} placeholder={d.name} maxlength="80" autocomplete="off" />
        </div>
        <div>
          <span class="lbl">Type</span>
          <div class="grid">
            {#each CHOICES as c (c)}
              <button type="button" class="choice" class:on={category === c} onclick={() => (category = c)}>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d={iconPath(c)} /></svg>
                <span>{CATEGORY[c]}</span>
              </button>
            {/each}
          </div>
        </div>
        <button class="primary wide" disabled={busy || (!category && !name.trim())}>
          {busy ? 'Saving…' : guided ? 'Save and next' : 'Save'}</button>
        {#if guided}<button type="button" class="ghost wide" onclick={() => (index += 1)}>Skip this one</button>{/if}
      </form>
    {/if}
  {/if}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  h2 { margin: 4px 0 6px; }
  .facts { margin-bottom: var(--s4); overflow-wrap: anywhere; }
  .lbl { display: block; font-size: 12px; font-weight: 600; color: var(--text-2); margin-bottom: 6px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 6px; }
  .choice { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 10px 4px; font-size: 12px;
            border-radius: var(--r-sm); text-align: center; line-height: 1.2; }
  .choice svg { width: 22px; height: 22px; fill: none; stroke: var(--text-2); stroke-width: 1.6; stroke-linecap: round;
                stroke-linejoin: round; }
  .choice.on { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); font-weight: 600; }
  .choice.on svg { stroke: var(--accent); }
  .wide { width: 100%; padding: 10px; }
</style>
