<script>
  import { api } from '../lib/api.js';
  let { onlogin, securePort = null } = $props();
  const plain = location.protocol === 'http:';
  let username = $state('');
  let password = $state('');
  let error = $state('');
  let busy = $state(false);

  async function submit(e) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      await api('/login', { method: 'POST', body: { username, password } });
      await onlogin();
    } catch (err) {
      error = err.message;
    }
    busy = false;
  }
</script>

<div class="wrap">
  <form class="card stack" onsubmit={submit}>
    <img class="logo" src="/icon.svg" alt="" />
    <div>
      <h1>Scavenger</h1>
      <p class="muted">Sign in to see your network.</p>
    </div>
    <div>
      <label for="u">Username</label>
      <!-- svelte-ignore a11y_autofocus -->
      <input id="u" bind:value={username} autocomplete="username" autocapitalize="none" autofocus />
    </div>
    <div>
      <label for="p">Password</label>
      <input id="p" type="password" bind:value={password} autocomplete="current-password" />
    </div>
    {#if error}<p class="error">{error}</p>{/if}
    <button class="primary" disabled={busy || !username || !password}>Sign in</button>
    {#if plain && securePort}<p class="small muted">Not encrypted. <a href={`https://${location.hostname}:${securePort}/`}>Use the secure address</a></p>{/if}
  </form>
</div>

<style>
  .wrap { min-height: 100%; display: grid; place-items: center; padding: var(--s4); }
  form { width: min(340px, calc(100vw - 32px)); }
  .logo { width: 44px; height: 44px; }
  p { margin: 4px 0 0; }
  button { width: 100%; padding: 10px; }
</style>
