<script>
  // The drawing board: add, drag, connect and remove. Nothing is saved until Save, and everything can be undone.
  import { onMount, setContext, tick } from 'svelte';
  import { Background, ConnectionMode, Controls, SvelteFlow, useSvelteFlow } from '@xyflow/svelte';
  import '@xyflow/svelte/dist/style.css';
  import BoardDevice from './BoardDevice.svelte';
  import BoardNetwork from './BoardNetwork.svelte';
  import { api } from '../lib/api.js';
  import * as G from '../lib/board.js';
  import SwitchPorts from './SwitchPorts.svelte';
  import { SPEEDS, pending, portsOf, relink } from '../lib/ports.js';
  import { speed } from '../lib/layout.js';
  import { CATEGORY, iconPath, label } from '../lib/devices.js';

  let { onclose, onsaved } = $props();
  const flow = useSvelteFlow();
  const nodeTypes = { device: BoardDevice, network: BoardNetwork };
  const NETWORK = 'M4 5h16v14H4zM4 9h16';
  const KINDS = ['network', 'switch', 'access_point', 'router', 'server', 'nas', 'computer', 'camera', 'iot_other'];
  const kindName = (k) => (k === 'network' ? 'Network' : k === 'access_point' ? 'Wi-Fi' : label(k));
  const ROLE = { main: 'Everyday devices', servers: 'Servers', iot: 'Smart devices', guest: 'Guests', management: 'Management', other: 'Other' };

  let board = $state.raw(null); // the one truth; the canvas is drawn from it
  let nodes = $state.raw([]);
  let edges = $state.raw([]);
  let past = $state.raw([]);
  let future = $state.raw([]);
  let error = $state('');
  let busy = $state(false);
  let leaving = $state(false);
  let browse = $state(false); // the list of devices not in the design
  let link = $state(null);
  let drag = $state(null); // something being dragged from the toolbar
  let canvasEl;
  const ui = $state({ selected: null, from: null, over: null, join: null });
  setContext('board', ui);

  const dirty = $derived(past.length > 0);
  const net = $derived(board?.networks.find((n) => n.id === ui.selected));
  const item = $derived(board?.items.find((i) => i.id === ui.selected));
  const chosen = $derived(link ? board?.links.find((l) => `l|${l[0]}|${l[1]}` === link) : null);
  const known = $derived(chosen ? G.measured(board, chosen) : null);
  const nameOf = (id) => (id === 'internet' ? 'Internet' : (board.items.find((i) => i.id === id) ?? board.networks.find((n) => n.id === id))?.name);
  const joined = $derived(ui.selected ? board?.links.filter((l) => l.includes(ui.selected)) ?? [] : []);
  const deviceIds = $derived(new Set(board?.items.map((i) => i.id)));
  const ports = $derived(item?.category === 'switch' ? portsOf(board.links, board.ports[item.id], item.id, deviceIds) : null);
  const spares = $derived(board ? board.spare.length + board.spare_networks.length : 0);

  function draw(b) {
    board = b;
    const c = G.canvas(b, new Set(nodes.map((n) => n.id)), ui.selected);
    nodes = c.nodes;
    edges = c.edges.map((e) => (e.id === link ? { ...e, class: 'picked' } : e));
  }
  const copy = () => structuredClone(board);
  function change(fn) {
    const b = copy();
    fn(b);
    past = [...past.slice(-99), board];
    future = [];
    draw(b);
  }
  function undo() {
    if (!past.length) return;
    future = [board, ...future];
    const b = past.at(-1);
    past = past.slice(0, -1);
    clear();
    draw(b);
  }
  function redo() {
    if (!future.length) return;
    past = [...past, board];
    const b = future[0];
    future = future.slice(1);
    clear();
    draw(b);
  }
  function clear() { ui.selected = null; ui.from = null; link = null; browse = false; }

  onMount(async () => {
    try {
      await pending.flush?.();
      draw(G.settle(await api('/design/board')));
      await tick();
      setTimeout(() => {
        if (window.innerWidth >= 700) return flow.fitView({ padding: 0.08, maxZoom: 1 });
        const zoom = 0.55; // phones: a whole board is too small to touch, so start at the top, readable
        return flow.setViewport({ x: canvasEl.clientWidth / 2 - (board.internet.x + G.W / 2) * zoom, y: 24 - board.internet.y * zoom, zoom });
      }, 150);
    } catch (e) { error = e.message; }
  });

  async function save() {
    busy = true;
    error = '';
    const pick = (o, ...keys) => Object.fromEntries(keys.map((k) => [k, o[k] ?? undefined]));
    try {
      await api('/design/board', { method: 'PUT', body: { version: board.version, links: board.links, internet: board.internet, ports: board.ports,
        networks: board.networks.map((n) => pick(n, 'id', 'name', 'vlan', 'role', 'x', 'y')).map((n) => ({ ...n, name: (n.name ?? '').slice(0, 60) })),
        items: board.items.map((i) => ({ ...pick(i, 'id', 'category', 'network', 'status', 'x', 'y'), name: i.name.slice(0, 60) })) } });
      onsaved?.();
    } catch (e) {
      error = e.message;
      busy = false;
    }
  }
  function close() { if (dirty && !leaving) leaving = true; else onclose?.(); }

  // ---- adding
  const newId = () => `new:${Array.from(crypto.getRandomValues(new Uint8Array(8)), (n) => n.toString(16).padStart(2, '0')).join('')}`;
  function middle() {
    const r = canvasEl.getBoundingClientRect();
    return flow.screenToFlowPosition({ x: r.left + r.width / 2, y: r.top + r.height * (window.innerWidth < 700 ? 0.25 : 0.5) }); // phones: above the sheet
  }
  function add(kind, at) {
    const id = newId();
    change((b) => {
      if (kind === 'network') {
        const right = Math.max(0, ...b.networks.map((n) => n.x + G.size(b, n.id).width + 50));
        const top = b.networks.length ? Math.min(...b.networks.map((n) => n.y)) : 320;
        b.networks.push({ id, new: true, name: 'New network', vlan: null, role: 'other', subnet: null,
          ...(at ? { x: at.x - 120, y: at.y - 22 } : { x: right, y: top }) });
      } else {
        const p = at ?? middle();
        const i = { id, new: true, name: label(kind), category: kind, status: 'have', network: null, presence: 'present' };
        b.items.push(i);
        if (at) dropped(b, i, p.x - G.W / 2, p.y - G.H / 2);
        else { // tapped, not aimed: somewhere free, without joining any line
          const x = p.x - G.W / 2;
          const others = [b.internet, ...b.items.filter((k) => k !== i && !k.network)];
          let y = p.y - G.H / 2;
          let hit;
          while ((hit = others.find((k) => Math.abs(k.x - x) < G.W + 10 && Math.abs(k.y - y) < G.H + 10))) y = hit.y + G.H + 14;
          G.drop(b, i, x, y);
        }
      }
    });
    clear();
    ui.selected = id;
    draw(board);
    if (kind === 'network' && !at) {
      const r = G.rect(board, id);
      flow.setCenter(r.x + r.width / 2, r.y + r.height / 2, { zoom: Math.max(0.6, flow.getZoom()), duration: 300 });
    }
  }
  function dropped(b, i, x, y) {
    const onto = G.cardAt(b, i, { x, y });
    const free = !onto && G.JOINS.includes(i.category) && !b.links.some((l) => l.includes(i.id));
    const on = free ? G.linkAt(b, { x: x + G.W / 2, y: y + G.H / 2 }, i.id) : null;
    if (onto) { // plugged in: it goes back where it was, or next to what it was dropped on
      G.connect(b, onto.id, i.id);
      if (i.x != null) return;
      if (onto.network) { G.place(b, i, onto.network); return; }
      G.drop(b, i, x, onto.y + G.H + 70);
      return;
    }
    G.drop(b, i, x, y);
    if (on) {
      b.links = b.links.filter((l) => l !== on);
      G.connect(b, on[0], i.id);
      G.connect(b, i.id, on[1]);
    }
  }
  function addSpare(d) {
    change((b) => {
      b.spare = b.spare.filter((x) => x.id !== d.id);
      const i = { ...d };
      b.items.push(i);
      if (b.networks.some((n) => n.id === i.network)) G.place(b, i, i.network);
      else { const p = middle(); G.drop(b, i, p.x - G.W / 2, p.y - G.H / 2); }
    });
  }
  function addSpareNet(n) {
    change((b) => {
      b.spare_networks = b.spare_networks.filter((x) => x.id !== n.id);
      b.networks.push({ ...n });
      G.settle(b);
    });
  }

  // Dragging from the toolbar works with mouse and touch; a plain tap adds it in the middle.
  function press(e, kind) {
    if (e.button) return;
    drag = { kind, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function move(e) {
    if (!drag) return;
    drag = { ...drag, x: e.clientX, y: e.clientY, moved: drag.moved || Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) > 8 };
    const p = over(e);
    const card = p && drag.kind !== 'network' ? G.cardAt(board, { category: drag.kind }, { x: p.x - G.W / 2, y: p.y - G.H / 2 }) : null;
    ui.join = card?.id ?? null;
    ui.over = p && !card && drag.kind !== 'network' ? G.boxAt(board, p) : null;
  }
  function over(e) {
    const r = canvasEl.getBoundingClientRect();
    const here = e.clientX > r.left && e.clientX < r.right && e.clientY > r.top && e.clientY < r.bottom;
    return here ? flow.screenToFlowPosition({ x: e.clientX, y: e.clientY }, { snapToGrid: false }) : null;
  }
  let justDropped = false; // the click that follows a drag isn't a tap
  function release(e) {
    const d = drag;
    drag = null;
    ui.over = null;
    ui.join = null;
    justDropped = !!d?.moved;
    const p = d?.moved ? over(e) : null;
    if (p) add(d.kind, p);
  }
  function tap(kind) {
    if (justDropped) justDropped = false;
    else add(kind);
  }

  // ---- moving
  const absolute = (n) => {
    const box = n.parentId ? board.networks.find((k) => k.id === n.parentId) : null;
    return { x: n.position.x + (box?.x ?? 0), y: n.position.y + (box?.y ?? 0) };
  };
  function dragging({ targetNode }) {
    if (!targetNode || targetNode.type !== 'device' || targetNode.id === 'internet') return;
    const p = absolute(targetNode);
    ui.join = G.cardAt(board, board.items.find((k) => k.id === targetNode.id), p)?.id ?? null;
    ui.over = ui.join ? null : G.boxAt(board, { x: p.x + G.W / 2, y: p.y + G.H / 2 });
  }
  function moved({ targetNode: n }) {
    ui.over = null;
    ui.join = null;
    if (!n) return;
    const was = n.type === 'network' ? board.networks.find((k) => k.id === n.id) : n.id === 'internet' ? board.internet : board.items.find((k) => k.id === n.id);
    if (!was || (was.x === n.position.x && was.y === n.position.y)) return;
    const p = absolute(n);
    change((b) => {
      if (n.id === 'internet') Object.assign(b.internet, p);
      else if (n.type === 'network') Object.assign(b.networks.find((k) => k.id === n.id), p);
      else dropped(b, b.items.find((k) => k.id === n.id), p.x, p.y);
    });
  }

  // ---- choosing, connecting, removing
  function pick(id) {
    if (ui.from) {
      const from = ui.from;
      ui.from = null;
      if (id !== from) change((b) => G.connect(b, from, id));
      ui.selected = from;
      draw(board);
      return;
    }
    clear();
    ui.selected = id;
    draw(board);
  }
  function pickLink(id) {
    clear();
    link = id;
    draw(board);
  }
  function setPorts(v) {
    const id = item.id;
    change((b) => {
      b.links = relink(b.links, id, v, deviceIds);
      b.ports[id] = { count: v.count, ports: v.ports };
      const me = b.items.find((k) => k.id === id);
      const home = me.new && !me.network ? b.items.find((k) => k.network && !k.gateway && Object.values(v.ports).includes(k.id)) : null;
      if (home) G.place(b, me, home.network); // a new switch joins the network of the first thing plugged into it
    });
  }
  function setSpeed(v) {
    const at = board.links.indexOf(chosen);
    change((b) => { b.links[at] = v ? [...b.links[at].slice(0, 2), v] : b.links[at].slice(0, 2); });
  }
  function blank(e) {
    if (ui.from && e) return; // a missed tap doesn't stop connecting; Cancel does
    const redraw = link || ui.selected;
    clear();
    if (redraw) draw(board);
  }
  function remove() {
    if (link) {
      const at = edges.findIndex((e) => e.id === link);
      link = null;
      if (at >= 0) change((b) => b.links.splice(at, 1));
    } else if (ui.selected && ui.selected !== 'internet') {
      const id = ui.selected;
      clear();
      change((b) => {
        const i = b.items.find((k) => k.id === id);
        const n = b.networks.find((k) => k.id === id);
        G.removeThing(b, id);
        if (i && !i.new) b.spare.push({ ...i, x: null, y: null });
        if (n && !n.new) b.spare_networks.push({ ...n, x: null, y: null });
      });
    }
  }
  const edit = (patch) => change((b) => Object.assign(b.networks.find((k) => k.id === ui.selected) ?? b.items.find((k) => k.id === ui.selected), patch));
  function setVlan(e) {
    const v = e.currentTarget.value.trim();
    if (v === '') edit({ vlan: null });
    else if (/^\d+$/.test(v) && +v >= 1 && +v <= 4094) edit({ vlan: +v });
    else e.currentTarget.value = net.vlan ?? '';
  }
  function moveTo(id) {
    const me = item.id;
    change((b) => {
      const i = b.items.find((k) => k.id === me);
      const r = G.rect(b, me);
      if (id) G.place(b, i, id);
      else {
        const box = G.rect(b, i.network);
        Object.assign(i, { network: null, x: r.x, y: box ? box.y + box.height + 40 : r.y });
      }
    });
  }

  function key(e) {
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
    if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); remove(); }
    else if (e.key === 'Escape') blank();
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); if (e.shiftKey) redo(); else undo(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') { e.preventDefault(); redo(); }
  }
</script>

<svelte:window onkeydown={key} onbeforeunload={(e) => { if (dirty) e.preventDefault(); }} />

<div class="editor" role="dialog" aria-label="Design your network">
  <header class="row">
    <button class="ghost" onclick={close}>Cancel</button>
    <strong class="grow title">Your design</strong>
    <button class="ghost" onclick={undo} disabled={!past.length} aria-label="Undo">↶</button>
    <button class="ghost" onclick={redo} disabled={!future.length} aria-label="Redo">↷</button>
    <button class="primary" onclick={save} disabled={busy || !board || !dirty}>{busy ? 'Saving…' : 'Save'}</button>
  </header>
  {#if error}<p class="error bar">{error}</p>{/if}
  {#if leaving}
    <div class="row bar">
      <span class="grow">Leave without saving your changes?</span>
      <button onclick={() => (leaving = false)}>Keep editing</button>
      <button class="danger" onclick={onclose}>Leave</button>
    </div>
  {/if}
  <div class="tools" role="toolbar" aria-label="Add">
    {#each KINDS as k (k)}
      <button onpointerdown={(e) => press(e, k)} onpointermove={move} onpointerup={release} disabled={!board}
              onpointercancel={() => { drag = null; ui.over = null; ui.join = null; }} onclick={() => tap(k)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d={k === 'network' ? NETWORK : iconPath(k)} /></svg>{kindName(k)}
      </button>
    {/each}
    {#if spares}<button class:on={browse} onclick={() => { const b = !browse; blank(); browse = b; }}><b class="n">{spares}</b>Not in design</button>{/if}
  </div>

  <div class="canvas" bind:this={canvasEl}>
    <SvelteFlow bind:nodes bind:edges {nodeTypes} colorMode="system" minZoom={0.15} maxZoom={1.6} elementsSelectable={false}
                connectionMode={ConnectionMode.Loose} connectionRadius={36} zoomOnDoubleClick={false} deleteKey={null}
                proOptions={{ hideAttribution: true }} nodeDragThreshold={4} zIndexMode="manual"
                onconnect={(c) => change((b) => G.connect(b, c.source, c.target))}
                onnodedrag={dragging} onnodedragstop={moved}
                onnodeclick={({ node }) => pick(node.id)} onedgeclick={({ edge }) => pickLink(edge.id)} onpaneclick={() => blank(true)}>
      <Background gap={24} />
      <Controls showLock={false} />
    </SvelteFlow>

    {#if ui.from}
      <div class="sheet card slim row"><span class="grow">Now choose what to connect it to.</span><button class="small" onclick={() => { ui.from = null; }}>Cancel</button></div>
    {:else if link}
      <div class="sheet card">
        <h2>{nameOf(chosen?.[0])} – {nameOf(chosen?.[1])}</h2>
        {#if known}<p class="muted">{speed(known)}, reported by your router</p>
        {:else}<label class="wide">Speed<select value={chosen?.[2] ?? 0} onchange={(e) => setSpeed(+e.currentTarget.value)}><option value={0}>Not sure</option>{#each [...new Set([...SPEEDS, chosen?.[2]].filter(Boolean))] as m (m)}<option value={m}>{speed(m)}</option>{/each}</select></label>{/if}
        <div class="row"><span class="grow"></span><button class="danger" onclick={remove}>Remove</button></div>
      </div>
    {:else if browse && spares}
      <div class="sheet card">
        <div class="row"><h2 class="grow">Not in your design</h2><button class="ghost" onclick={() => blank()}>Done</button></div>
        <p class="small muted">On your network today. Tap to add.</p>
        {#each board.spare_networks as n (n.id)}<button class="spare" onclick={() => addSpareNet(n)}>+ {n.name} <span class="muted small">Network</span></button>{/each}
        {#each board.spare as d (d.id)}<button class="spare" onclick={() => addSpare(d)}>+ {d.name} <span class="muted small">{label(d.category)}</span></button>{/each}
      </div>
    {:else if net}
      <div class="sheet card">
        {#key net.id}
          {#if net.new}
            <label>Name<input value={net.name} maxlength="60" onchange={(e) => edit({ name: e.currentTarget.value.trim() || 'New network' })} /></label>
            <label>VLAN number (optional)<input value={net.vlan ?? ''} inputmode="numeric" onchange={setVlan} /></label>
          {:else}<h2>{net.name}</h2>{/if}
          <label>What it's for<select value={net.role} onchange={(e) => edit({ role: e.currentTarget.value })}>{#each Object.entries(ROLE) as [k, v] (k)}<option value={k}>{v}</option>{/each}</select></label>
        {/key}
        <div class="row"><button onclick={() => (ui.from = net.id)}>Connect</button><span class="grow"></span><button class="danger" onclick={remove}>Remove</button></div>
      </div>
    {:else if item}
      <div class="sheet card">
        {#key item.id}
          {#if item.new}
            <label>Name<input value={item.name} maxlength="60" onchange={(e) => edit({ name: e.currentTarget.value.trim() || label(item.category) })} /></label>
            <label>What it is<select value={item.category} onchange={(e) => edit({ category: e.currentTarget.value })}>{#each Object.entries(CATEGORY).filter(([k]) => k !== 'unknown') as [k, v] (k)}<option value={k}>{v}</option>{/each}</select></label>
            <div class="segmented">
              <button class:on={item.status === 'have'} onclick={() => edit({ status: 'have' })}>I have it</button>
              <button class:on={item.status === 'plan'} onclick={() => edit({ status: 'plan' })}>I plan to add it</button>
            </div>
          {:else}<h2>{item.name}</h2>{/if}
          <label class="wide">Network<select value={item.network ?? ''} onchange={(e) => moveTo(e.currentTarget.value)}><option value="">None</option>{#each board.networks as n (n.id)}<option value={n.id}>{n.name}</option>{/each}</select></label>
        {/key}
        {#if ports}<div class="wide"><SwitchPorts id={item.id} value={ports} things={board.items} measured={(e) => G.measured(board, [item.id, e])} onchange={setPorts} /></div>{:else if joined.length}<p class="small wide"><span class="muted">Connected to</span> {joined.map((l) => nameOf(l[0] === item.id ? l[1] : l[0])).join(', ')}</p>{/if}
        <div class="row"><button onclick={() => (ui.from = item.id)}>Connect</button><span class="grow"></span><button class="danger" onclick={remove}>Remove</button></div>
      </div>
    {:else if ui.selected === 'internet'}
      <div class="sheet card slim row"><span class="grow">Internet</span><button onclick={() => (ui.from = 'internet')}>Connect</button></div>
    {/if}
  </div>
  {#if drag?.moved}<div class="ghostcard" style="left:{drag.x}px;top:{drag.y}px">{kindName(drag.kind)}</div>{/if}
</div>

<style>
  .editor { position: fixed; inset: 0; z-index: 50; background: var(--bg); display: flex; flex-direction: column; }
  header { padding: 8px var(--s3); background: var(--surface); border-bottom: 1px solid var(--line); gap: 4px; }
  header .ghost { font-size: 15px; padding: 7px 10px; }
  header button:disabled { opacity: 0.4; }
  .title { text-align: center; }
  .bar { margin: 0; padding: 8px var(--s4); background: var(--warn-soft); }
  .tools { display: flex; gap: 6px; padding: 8px var(--s3); overflow-x: auto; background: var(--surface); border-bottom: 1px solid var(--line); flex: none; }
  .tools button { flex: none; display: flex; flex-direction: column; align-items: center; gap: 2px; font-size: 12px; min-width: 70px; padding: 6px 8px;
                  touch-action: pan-x; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; cursor: grab; }
  .tools button.on { border-color: var(--accent); }
  .tools svg { width: 22px; height: 22px; fill: none; stroke: var(--accent); stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
  .tools .n { height: 22px; line-height: 22px; color: var(--accent); }
  .canvas { flex: 1; min-height: 0; position: relative; }
  .sheet { position: absolute; right: 16px; top: 16px; width: 300px; max-height: calc(100% - 32px); overflow-y: auto; z-index: 20;
           box-shadow: var(--shadow-pop); padding: var(--s4); display: flex; flex-direction: column; gap: 12px; }
  .sheet.slim { flex-direction: row; }
  .sheet label { margin: 0; }
  .sheet p { margin: 0; }
  .sheet .segmented button { flex: 1; padding: 5px 8px; }
  .spare { text-align: left; flex: none; }
  .ghostcard { position: fixed; z-index: 60; transform: translate(-50%, -50%); pointer-events: none; background: var(--surface);
               border: 1px solid var(--accent); border-radius: var(--r); box-shadow: var(--shadow-pop); padding: 16px 30px; font-weight: 600; }
  .canvas :global(.svelte-flow) { --xy-background-color: var(--bg); --xy-edge-stroke: var(--text-3); --xy-edge-stroke-width: 2;
    --xy-controls-button-background-color: var(--surface); --xy-controls-button-color: var(--text); --xy-controls-button-border-color: var(--line); }
  .canvas :global(.svelte-flow__node) { padding: 0; border: 0; background: none; box-shadow: none; }
  .canvas :global(.svelte-flow__node-network) { pointer-events: none !important; } /* pan through a box; its title moves it */
  .canvas :global(.svelte-flow .svelte-flow__handle) { opacity: 0; pointer-events: all; width: 12px; height: 12px; background: var(--accent); border: 2px solid var(--surface); }
  .canvas :global(.svelte-flow__node:hover .svelte-flow__handle), .canvas :global(.node.selected .svelte-flow__handle),
  .canvas :global(.net.selected .svelte-flow__handle) { opacity: 1; }
  .canvas :global(.svelte-flow__edge) { cursor: pointer; }
  .canvas :global(.svelte-flow__edge-textbg) { fill: var(--bg); }
  .canvas :global(.svelte-flow__edge-text) { fill: var(--text-2); font-size: 12px; }
  .canvas :global(.svelte-flow__edge.slow path) { stroke: var(--warn); }
  .canvas :global(.svelte-flow__edge.picked path) { stroke: var(--accent); stroke-width: 3; }
  @media (max-width: 700px) { .sheet { left: 8px; right: 8px; top: auto; bottom: 8px; width: auto; max-height: 55%; gap: 8px; padding: 12px; }
    .sheet:not(.slim):has(select) { display: grid; grid-template-columns: 1fr 1fr; }
    .sheet > .row, .sheet > .segmented, .sheet > h2, .sheet > .wide { grid-column: 1 / -1; } }
</style>
