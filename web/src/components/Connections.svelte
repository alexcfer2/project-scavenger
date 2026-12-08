<script>
  // Everything Scavenger can connect to, in one place.
  let { connections, onclose, onopen } = $props();
  const ALL = [
    ['opnsense', 'connect-router', 'Router', 'OPNsense: every network and device'],
    ['proxmox', 'connect-proxmox', 'Proxmox', 'VMs and containers'],
    ['docker', 'connect-docker', 'Docker', 'The apps on your machines'],
    ['nas', 'connect-nas', 'NAS', 'Synology: storage, health and network ports'],
    ['homeassistant', 'connect-ha', 'Home Assistant', 'Alerts on your phone and dashboards'],
    ['tailscale', 'connect-tailscale', 'Tailscale', 'Devices that reach you from afar'],
    ['wg', 'connect-wireguard', 'WireGuard', 'Who has a key to your network'],
    ['cloudflare', 'connect-cloudflare', 'Cloudflare', 'What the internet can reach'],
  ];
</script>

<aside class="card panel">
  <button class="ghost back" onclick={onclose}>‹ Back</button>
  <h2>Connections</h2>
  <p class="small muted">Each one adds to your map. Scavenger only ever reads.</p>
  {#each ALL as [kind, panel, name, gives] (kind)}
    {@const c = connections[kind]}
    <button class="item" onclick={() => onopen(panel)}>
      <span class="grow"><b>{name}</b><br /><span class="small muted">{gives}</span></span>
      <span class="small" class:ok={c && !c.error} class:warn={c?.error}>{c?.error ? 'Needs attention' : c ? (kind === 'docker' && c.count > 1 ? `✓ ${c.count} machines` : '✓ Connected') : 'Connect'} ›</span>
    </button>
  {/each}
</aside>

<style>
  .panel { height: 100%; overflow-y: auto; }
  .back { margin: -8px 0 8px -12px; }
  .item { display: flex; align-items: center; gap: 12px; width: 100%; text-align: left; margin-top: 8px; padding: 12px 14px; }
  .item > :last-child { white-space: nowrap; color: var(--accent); }
  .item > .ok { color: var(--positive); }
  .item > .warn { color: var(--warn); font-weight: 600; }
</style>
