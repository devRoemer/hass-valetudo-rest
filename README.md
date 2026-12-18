# Valetudo (REST) for Home Assistant

A Home Assistant integration for [Valetudo](https://valetudo.cloud) robots that talks to the
**Valetudo REST API** directly, so **no MQTT broker is needed**.

It brings the features of [Hypfer/hass-valetudo](https://github.com/Hypfer/hass-valetudo) and of the
[FaserF/hass-valetudo](https://github.com/FaserF/hass-valetudo) fork. Those two only add to the entities
that Valetudo's MQTT discovery creates. This integration creates the entities itself.

## How it works

* **Push:** state attributes and the map come in over Valetudo's Server-Sent-Events endpoints
  (`/api/v2/robot/state/attributes/sse`, `/api/v2/robot/state/map/sse`). If SSE drops, the integration
  polls those endpoints until the stream is back.
* **Poll (30 s):** consumables, statistics, Wi-Fi, segments, settings, events and the updater state.
* Only the capabilities your robot reports get entities.

## Entities

| Platform | Entities |
|---|---|
| vacuum | start / stop / pause / return home / locate / fan speed, `send_command` (see below) |
| camera | **Map**: a rendered PNG with the raw `ValetudoMap` embedded as zTXt chunk, the same format as the MQTT map camera. This keeps [lovelace-valetudo-map-card](https://github.com/Hypfer/lovelace-valetudo-map-card) working |
| sensor | battery, status, status flag, error, dock status, current/total clean time and area, clean count, Wi-Fi signal/SSID/IP, map segments, **estimated segment** (hass-valetudo), last event, one sensor per consumable |
| binary_sensor | attachments (mop, water tank, dustbin), problem |
| select | fan speed, water usage, operation mode (with the `valetudo:` icons), **room selection** (fork) |
| switch | carpet boost, child lock, obstacle avoidance, pet obstacle avoidance, collision-avoidant navigation, obstacle images, do-not-disturb, … |
| number | speaker volume |
| button | locate, test speaker, clean selected room, consumable resets (disabled by default), dock actions |
| update | **Valetudo firmware** (fork): latest release from GitHub, install via Valetudo's updater with progress |

The robot's MAC address is added to the device when a router `device_tracker` knows the robot's IP (fork feature).

## Services

* `valetudo_rest.extract_map_data`: returns the map with unpacked pixels. Takes a device, this
  integration's map camera, **or any camera with an embedded ValetudoMap** (e.g. the MQTT one).
* `valetudo_rest.clean_room`: one room by `room_id` or `room_name`, with `iterations` (fork).
* `valetudo_rest.clean_segments`: several rooms by IDs or names, with `iterations` and `custom_order`.

`vacuum.send_command` understands the following:

```yaml
action: vacuum.send_command
target: {entity_id: vacuum.staubsauger}
data:
  command: segment_cleanup        # or zoned_cleanup, go_to
  params: {segment_ids: ["1", "2"], iterations: 1}
```

Any capability name also works as the command. Its `params` are sent as the PUT body, for example
`command: MappingPassCapability`, `params: {action: start_mapping}`.

## Icons

The Valetudo iconset (`valetudo:fan-high`, `valetudo:water-low`, `valetudo:mode-mop`, …) loads
automatically and works anywhere in Home Assistant.

## Differences to the MQTT-based integrations

* The **room selection** select does not start cleaning on its own. Use the *Clean selected room* button
  or `clean_room`.
* The domain is `valetudo_rest`, so this integration can run next to `valetudo` (Hypfer or FaserF) and
  Valetudo's MQTT entities.

## Installation

1. Copy `custom_components/valetudo_rest` into your HA `custom_components` folder (or add this repo to HACS).
2. Restart HA. Valetudo robots are discovered via zeroconf (`_valetudo._tcp`). You can also add
   **Valetudo (REST)** by hand with the robot's IP. Username and password are only needed if HTTP basic
   auth is enabled in Valetudo.
3. HA must reach the robot on port 80, so check your firewall/VLAN rules.

## Tests

```bash
pip install -r requirements_test.txt
pytest --cov=custom_components/valetudo_rest --cov-branch
```

Most tests run Home Assistant against a **fake Valetudo robot** (`tests/fake_valetudo.py`). The fake is a
local HTTP server with the REST API, SSE push and the updater state machine, and it records every request
the integration sends. Each feature is checked twice: for the request that reaches the robot and for the
state that ends up in HA. That covers every platform, the services, the config/reauth/reconfigure/options
flows, SSE push, reconnects and fallback polling, firmware update installs, diagnostics, and the error paths.

`tests/test_live.py` also runs against a real robot when `VALETUDO_HOST` is set. It only sends GET requests:

```bash
VALETUDO_HOST=192.168.x.y pytest tests/test_live.py
```

## License

Apache 2.0. `map_utils.py` and `res/icons.js` are taken from Hypfer/hass-valetudo (Apache 2.0).
