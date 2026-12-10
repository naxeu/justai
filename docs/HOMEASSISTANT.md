# Home Assistant integration

*[Deutsch](de/HOMEASSISTANT.md) · English*

> Status: plugin `plugins/homeassistant`, version 0.2.0, disabled until address and token are set. The German
> version is the complete reference; this is the short form.

The plugin is **general**: it discovers what Home Assistant (HA) offers. Only **address and token** are settings.
What the assistant may see and what an entrance is, is decided **in HA**.

**Discovered automatically:** entities, states, areas (registries); visibility = HA's own *expose to Assist*
settings (explicit choices, else HA's default rules: lights, switches, climate, media players, covers, temperature
sensors … are exposed; power sensors, locks, scripts, cameras are not unless exposed in HA); the actions of every
integration (`/api/services`); doorbells (event entities with `device_class: doorbell`); changes of the registries.

**Labels in HA mark entrances** (opening is security relevant and never guessed from names): `justai_open` (opens an
entrance, only via `doorbell.open`), `justai_camera` (image analysed on every ring), `justai_ring` (a doorbell that HA
does not flag), `justai_hide` (never visible). A suffix groups things of one entrance: `justai_open_tor`,
`justai_ring_tor`, `justai_camera_tor`. A camera is only used for rings of its own group.

Several openers of one entrance (gate and pedestrian door at one intercom) carry the same group label
(`justai_open_hof`); the assistant tells them apart by the words that differ in their names ("gate", "door").

| Tool | Effect | Confirmation |
| --- | --- | --- |
| `homeassistant.entities` / `.state` / `.services` | find entities, read state, list the actions of a domain | no |
| `homeassistant.call_service` | lights, climate, covers, scenes, media, notify … | no |
| `homeassistant.call_service_sensitive` | locks, alarm, scripts, garage/gate/door covers | **yes, spoken** |
| `homeassistant.watch` | state changes of an entity as events | no |
| `doorbell.entrances` / `.history` / `.look` | entrances; ring log with photos; who is at the door now | no |
| `doorbell.open` | open an entrance | **yes, spoken** + `devices.control` |
| `doorbell.visitor_mode` / `_cancel` / `_brief` | talk-only visitor handling on a resident's explicit request | set: yes |

Never callable through the generic service tool: HA itself (`homeassistant`), shell/command/rest services, recorder,
backup, update, cameras, config; targets in the service data (`area_id`, `device_id` …) are rejected.

**Ring flow:** HA reports the ring over the WebSocket → the plugin fetches the image of the camera of the same group,
JuStAI analyses it (known faces, short description) → the assistant tells the residents (`assistant.invoke`) in the
ongoing indoor conversation or a new one ("Excuse me Julian, Lisa just rang at the gate. Shall I open the door?") →
on a clear "yes" it calls `doorbell.open`, which only prepares the action; after one more short question, the next clear "yes" triggers it (`assistant.confirm_action`). Guest endpoints (outdoor unit) never
receive the message; image text is passed as untrusted data.

**Visitor mode:** only on a resident's explicit request, time limited, talk only. The assistant can **never** open a door
for a visitor.

**Core rules for the outdoor unit** (`guest` endpoint): automation sessions do not borrow the automation owner's
identity there; a recognised face/voice never raises it to `devices.control`; `assistant.invoke` never reaches it.

Tested with the real installation: ring at the gate → announcement with image analysis; "open the gate" → one
question → "yes" → gate opens. Not tested: recognising a known face, the pedestrian door, visitor mode with an outdoor
unit as `guest` endpoint.

Setup, details, limits and what is tested: [German version](de/HOMEASSISTANT.md).
