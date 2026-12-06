<script>
  // Pick a home device, or "not at home". `value` undefined: not answered yet.
  let { nodes, value, none = 'Not at home', disabled = false, onpick, label } = $props();
  const list = $derived(nodes.filter((n) => n.presence !== 'absent' || n.id === value)
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })));
</script>

<select aria-label={label} {disabled} value={value === undefined ? '?' : value ?? ''}
        onchange={(e) => e.currentTarget.value !== '?' && onpick(e.currentTarget.value || null)}>
  {#if value === undefined}<option value="?">Choose…</option>{/if}
  {#each list as n (n.id)}<option value={n.id}>{n.name}</option>{/each}
  <option value="">{none}</option>
</select>
