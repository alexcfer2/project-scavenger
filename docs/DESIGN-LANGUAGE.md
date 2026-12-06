# Scavenger — design language

Decision (founder, 2026-12-06): Scavenger adopts the look and feel of **Razão** (a sibling product), so the
family of tools feels the same. Principles are adapted to a network tool; tokens are copied as-is.

## Principles

1. **One question per screen.** *What's on my network?* (Inventory) · *How is it connected?* (Topology) ·
   *Is it how I want it?* (Gaps) · *What changed?* (Activity). The answer that matters is the biggest thing.
2. **Content first.** The graph and the device list are the interface; chrome, borders and buttons recede.
   Plain words ("Not seen for 3 days", "Can't check: no switch access"), not protocol jargon, unless asked.
3. **Depth on demand.** Map → device → its facts → the raw observations and their source. Same data, more detail.
4. **Ask only when unsure.** Identify devices automatically; when unsure ask one short question
   ("Is this a printer?") and learn from the answer.
5. **Calm.** No alarm-red dashboards. Red only for things that need action (an unexpected device on the IoT
   VLAN). Notifications only for changes the user cares about.
6. **Honest about blind spots.** What Scavenger can't verify is shown as calmly and clearly as what it can.
7. **Desktop first, in the browser:** sidebar + content + inspector (select a node, its details open on the
   right). Keyboard first: command palette (Ctrl/⌘+K), arrow keys, undo. Usable on a phone for checking.
8. **Accessible.** WCAG AA contrast, dark mode, full keyboard use, table views of everything on the graph.

## Tokens (from Razão `web/src/app.css`)

```css
:root {
  --font: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI Variable Text", "Segoe UI", Roboto, sans-serif;
  --mono: ui-monospace, "SF Mono", "Cascadia Mono", Consolas, monospace;
  --bg: #f5f5f7; --surface: #ffffff; --surface-2: #fbfbfd; --sidebar: #ececef; --line: #e2e2e7;
  --text: #1d1d1f; --text-2: #4f4f54; --text-3: #636368;
  --accent: #2F6496; --accent-soft: #DCEBF8;
  --positive: #1f7a46; --negative: #b3261e; --warn: #8a5a00; --warn-soft: #fdf3e1;
  --focus: 0 0 0 3px rgba(47, 100, 150, 0.3);
  --r-sm: 8px; --r: 12px; --r-lg: 16px;
  --shadow: 0 1px 2px rgba(0,0,0,.04), 0 4px 16px rgba(0,0,0,.04); --shadow-pop: 0 12px 40px rgba(0,0,0,.18);
  --s1: 4px; --s2: 8px; --s3: 12px; --s4: 16px; --s5: 24px; --s6: 32px; --s7: 48px;
  color-scheme: light dark;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #161617; --surface: #1f1f21; --surface-2: #232326; --sidebar: #1b1b1d; --line: #333336;
    --text: #f5f5f7; --text-2: #b0b0b5; --text-3: #98989d;
    --accent: #6FA0D8; --accent-soft: #1C2E44;
    --positive: #5cc48a; --negative: #ff7b72; --warn: #f0c060; --warn-soft: #3a2e17;
    --shadow: 0 1px 2px rgba(0,0,0,.3); --shadow-pop: 0 12px 40px rgba(0,0,0,.6);
  }
}
```

Type: body 14px/1.45; h1 28px/700; section labels 13px uppercase `--text-2`; cards `--surface`,
`--r-lg`, `--shadow`, padding `--s5`.

## Scavenger-specific mappings (proposed)

| Gap state | Colour | Why |
|---|---|---|
| Compliant | `--positive` (subtle) | Fine, stays quiet |
| Missing, misplaced | `--negative` | Needs action |
| Unexpected, mismatched | `--warn` / `--warn-soft` | Worth a look |
| Unknown, stale, ambiguous | `--text-3`, dashed outline | Blind spot, not an error |
| Ignored | `--text-3`, faded | Out of the way |

Never colour alone: every state also has an icon and a word.

## Open

- **Frontend framework.** Razão is built with **Svelte**; Scavenger's approved stack (D9) says React + React
  Flow. Sharing components across the product family favours Svelte + **Svelte Flow** (same xyflow team and
  feature set as React Flow). See CONCEPT D11.
