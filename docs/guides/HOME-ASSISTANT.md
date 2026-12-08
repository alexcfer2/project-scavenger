# Scavenger in Home Assistant

See what's different from your network's design, and what needs a look, on your dashboards and phone.

## Set it up

1. **Install it.** In HACS: **⋮ → Custom repositories**, add `https://github.com/alexcfer2/project-scavenger` as an **Integration**, then
   download **Scavenger** and restart Home Assistant. (Without HACS: copy `custom_components/scavenger` into your `config/custom_components`.)
2. **Get a code.** In Scavenger: your account menu → **Connections → Home Assistant → Create a code**.
3. **Connect.** In Home Assistant: **Settings → Devices & services → Add integration → Scavenger**, and paste the code.

Give Scavenger a fixed address in your router first: Home Assistant looks for it at the address in the code.

## What you get

| | |
|---|---|
| **Differences from design** | How many, with the list in its `items` attribute |
| **Things to look at** | The same as "What we noticed" in Scavenger |
| **Devices** | How many are on your network |
| **Internet download** and **upload** | Scavenger's latest test. Switch on nightly tests in Scavenger → Health |
| **Change** | The latest change, in the logbook |

It looks every five minutes. Scavenger itself scans hourly, so a new device can take an hour to show up. With **ping tracking** on (Scavenger →
Health), an always-on device that goes missing shows up in about half an hour.

## Get told on your phone

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Falexcfer2%2Fproject-scavenger%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fscavenger%2Ftell_me.yaml)

Only new things: not what was there when you connected, not again after a restart, and not something that comes and goes.

For your own automations, use the event `scavenger_change`. Its data: `type` (`difference`, `alert`, `difference_resolved` or
`alert_resolved`), `title`, `explanation`.

## A dashboard card

A **Markdown** card. Change the entity names if yours differ.

```yaml
type: markdown
title: Network
content: >
  {% set d = state_attr('sensor.scavenger_differences_from_design', 'items') or [] %}
  {% set a = state_attr('sensor.scavenger_things_to_look_at', 'items') or [] %}
  {% if states('sensor.scavenger_devices') in ['unavailable', 'unknown'] %}Scavenger isn't answering.
  {% elif not d and not a %}✅ Everything matches your design.
  {% else %}{% for i in d %}
  - **{{ i.title }}** {{ i.explanation }}{% endfor %}{% for i in a %}
  - {{ i.title }}{% endfor %}{% endif %}
```

## Is it safe?

The code can only read what's in the table above, not your map or connections. Scavenger gets no access to Home Assistant. Remove the code in Scavenger
and it stops working at once.
