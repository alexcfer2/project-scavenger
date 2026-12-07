<script>
  import { api } from '../lib/api.js';
  import { restore } from '../lib/restore.js';
  let { ondone } = $props();

  let step = $state(1);
  let code = $state('');
  let name = $state('');
  let username = $state('');
  let password = $state('');
  let error = $state('');
  let busy = $state(false);
  let file = $state(null);
  let passphrase = $state('');
  async function bringBack(e) {
    e.preventDefault();
    busy = true;
    error = '';
    try { await restore(file, { passphrase, code: code.trim() }, code.trim()); } catch (err) { error = err.message; }
    busy = false;
  }
  const command = 'docker logs scavenger 2>&1 | grep "Setup code"';

  function next(e) {
    e.preventDefault();
    error = '';
    step = 2;
  }

  async function create(e) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      await api('/setup', { method: 'POST', body: { code: code.trim(), name, username, password } });
      await ondone();
    } catch (err) {
      error = err.message;
      if (err.status === 403) step = 1;
    }
    busy = false;
  }
</script>

<div class="wrap">
  {#if step === 1}
    <form class="card stack" onsubmit={next}>
      <img class="logo" src="/icon.svg" alt="" />
      <div>
        <h1>Welcome to Scavenger</h1>
        <p class="muted">See your whole network, and keep it the way you want it.</p>
      </div>
      <div>
        <label for="code">Setup code</label>
        <!-- svelte-ignore a11y_autofocus -->
        <input id="code" bind:value={code} autocomplete="off" autocapitalize="none" spellcheck="false" autofocus />
        <p class="small muted">To make sure it's you, copy the code from Scavenger's log on the machine it runs on:</p>
        <code class="cmd">{command}</code>
      </div>
      {#if error}<p class="error">{error}</p>{/if}
      <button class="primary" disabled={!code.trim()}>Continue</button>
      <button type="button" class="ghost" disabled={!code.trim()} onclick={() => { error = ''; step = 3; }}>Restore from a backup instead</button>
    </form>
  {:else if step === 3}
    <form class="card stack" onsubmit={bringBack}>
      <div>
        <h1>Restore a backup</h1>
        <p class="muted">Everything comes back as it was, including your account.</p>
      </div>
      <input type="file" accept=".scavenger" aria-label="Backup file" onchange={(e) => (file = e.currentTarget.files[0])} />
      <div>
        <label for="rph">The file's passphrase</label>
        <input id="rph" type="password" bind:value={passphrase} autocomplete="off" />
      </div>
      {#if error}<p class="error">{error}</p>{/if}
      <button class="primary" disabled={busy || !file || !passphrase}>{busy ? 'Restoring…' : 'Restore'}</button>
      <button type="button" class="ghost" onclick={() => (step = 1)}>Back</button>
    </form>
  {:else}
    <form class="card stack" onsubmit={create}>
      <div>
        <h1>Create your account</h1>
        <p class="muted">You'll use it to sign in to Scavenger.</p>
      </div>
      <div>
        <label for="name">Your name</label>
        <!-- svelte-ignore a11y_autofocus -->
        <input id="name" bind:value={name} autocomplete="name" autofocus />
      </div>
      <div>
        <label for="user">Username</label>
        <input id="user" bind:value={username} autocomplete="username" autocapitalize="none" spellcheck="false" />
      </div>
      <div>
        <label for="pw">Password</label>
        <input id="pw" type="password" bind:value={password} autocomplete="new-password" />
        <p class="small muted">At least 10 characters.</p>
      </div>
      {#if error}<p class="error">{error}</p>{/if}
      <button class="primary" disabled={busy || !name.trim() || !username.trim() || password.length < 10}>
        {busy ? 'Creating…' : 'Create account'}
      </button>
      <button type="button" class="ghost" onclick={() => (step = 1)}>Back</button>
    </form>
  {/if}
</div>

<style>
  .wrap { min-height: 100%; display: grid; place-items: center; padding: var(--s4); }
  form { width: min(380px, calc(100vw - 32px)); }
  .logo { width: 48px; height: 48px; }
  p { margin: 4px 0 0; }
  button { width: 100%; padding: 10px; }
  .cmd {
    display: block; margin-top: 8px; padding: 8px 10px; border-radius: var(--r-sm); background: var(--sidebar);
    font-family: var(--mono); font-size: 12px; overflow-x: auto; white-space: nowrap; user-select: all;
  }
</style>
