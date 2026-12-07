<script>
  import { onMount } from 'svelte';
  import { api } from './lib/api.js';
  import Setup from './pages/Setup.svelte';
  import Login from './pages/Login.svelte';
  import Home from './pages/Home.svelte';

  let session = $state(null); // { claimed, user }

  async function refresh() {
    session = await api('/session');
  }
  onMount(refresh);
</script>

{#if session === null}
  <div class="center muted">Loading…</div>
{:else if !session.claimed}
  <Setup ondone={refresh} />
{:else if !session.user}
  <Login onlogin={refresh} securePort={session.https_port} />
{:else}
  <Home user={session.user} onlogout={refresh} />
{/if}

<style>
  .center { height: 100%; display: grid; place-items: center; }
</style>
