<p align="center">
  <img src="custom_components/valetudo_rest/brand/icon@2x.png" width="96" alt="">
</p>

<h1 align="center">Valetudo (REST)</h1>

<p align="center">
  <a href="https://hacs.xyz/"><img alt="HACS custom" src="https://img.shields.io/badge/HACS-custom-41BDF5"></a>
  <img alt="Home Assistant 2026.3+" src="https://img.shields.io/badge/Home%20Assistant-2026.3%2B-18BCF2?logo=homeassistant&logoColor=white">
  <a href="LICENSE"><img alt="License Apache 2.0" src="https://img.shields.io/github/license/devRoemer/hass-valetudo-rest"></a>
</p>

<p align="center">
  <b>Your <a href="https://valetudo.cloud/">Valetudo</a> robot in Home Assistant, without an MQTT broker.</b><br>
  The integration talks to Valetudo's REST API directly and gets state and map changes pushed the moment they happen.<br>
  It creates only the entities your robot supports.
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="https://github.com/devRoemer/hass-valetudo-rest/wiki">Documentation</a> ·
  <a href="https://github.com/devRoemer/hass-valetudo-rest/wiki/Migrating-from-MQTT">Migrating from MQTT</a>
</p>

## Quick start

1. Search for **Valetudo (REST)** in the Home Assistant marketplace (or HACS), download it and restart Home
   Assistant.

   The search finds it once [hacs/default#16713](https://github.com/hacs/default/pull/16713) is merged. Until then,
   add this repository first, with this button:

   [![Open this repository in your Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=devRoemer&repository=hass-valetudo-rest&category=integration)

   or by adding `https://github.com/devRoemer/hass-valetudo-rest` as a custom repository of type *Integration*.
2. Robots in the same network show up under **Settings → Devices & services** by themselves. Otherwise use
   **Add integration → Valetudo (REST)** and enter the robot's IP address. Username and password are only needed
   if HTTP basic auth is on in Valetudo.
3. Home Assistant must reach the robot on port 80. If they are in different VLANs, allow that in your firewall
   ([installation](https://github.com/devRoemer/hass-valetudo-rest/wiki/Installation)).

That's it: the vacuum, its sensors, settings and the map are there. To clean the kitchen from an automation,
assign your Home Assistant areas to the robot's rooms once
([room cleaning](https://github.com/devRoemer/hass-valetudo-rest/wiki/Room-cleaning)):

```yaml
action: vacuum.clean_area
target:
  entity_id: vacuum.staubsauger
data:
  cleaning_area_id: kitchen
```

## Why this integration?

Valetudo's own Home Assistant support goes through MQTT: you need a broker, logins for it, and the robot publishes
everything there. This integration needs none of that.

- **No broker.** Home Assistant talks to the robot directly. One firewall rule (HA → robot, port 80) is all the
  network setup.
- **Live, not polled.** Status, battery, attachments and the map arrive over Valetudo's push streams (Server-Sent
  Events), as fast as with MQTT. Settings and statistics are polled every 5 minutes and right after you change
  something.
- **Only what your robot can do.** Entities come from the capabilities the robot reports. A robot without a dock gets
  no dock buttons; a select only offers the values your robot supports.
- **More of Valetudo.** Besides what the MQTT integration offers: Home Assistant's room cleaning
  (`vacuum.clean_area`), dock and cleaning settings, Valetudo quirks, timers, do-not-disturb times, new-map handling,
  robot events for notifications, and Valetudo firmware updates.
- **Several rooms from the dashboard.** Two tile card features come with the integration: a dropdown to tick
  several rooms and a button that cleans them
  ([room cleaning](https://github.com/devRoemer/hass-valetudo-rest/wiki/Room-cleaning#several-rooms-from-a-dashboard)).
- **Works with the map card.** The map camera embeds the raw map like Valetudo's MQTT camera does, so
  [lovelace-valetudo-map-card](https://github.com/Hypfer/lovelace-valetudo-map-card) keeps working.
- **In your language.** Names, values and robot error messages in 17 languages: English and German, plus Czech,
  Danish, Dutch, French, Italian, Japanese, Norwegian, Polish, Portuguese (PT and BR), Russian, Simplified Chinese,
  Spanish, Swedish and Ukrainian. Those were machine-translated, so
  [corrections](CONTRIBUTING.md) are welcome.

## Documentation

The full documentation is in the **[wiki](https://github.com/devRoemer/hass-valetudo-rest/wiki)**:

- **Getting started:** [installation](https://github.com/devRoemer/hass-valetudo-rest/wiki/Installation),
  [migrating from MQTT](https://github.com/devRoemer/hass-valetudo-rest/wiki/Migrating-from-MQTT)
- **Using it:** [entities](https://github.com/devRoemer/hass-valetudo-rest/wiki/Entities),
  [room cleaning](https://github.com/devRoemer/hass-valetudo-rest/wiki/Room-cleaning),
  [the map](https://github.com/devRoemer/hass-valetudo-rest/wiki/Map),
  [events and notifications](https://github.com/devRoemer/hass-valetudo-rest/wiki/Events-and-notifications),
  [timers and do-not-disturb](https://github.com/devRoemer/hass-valetudo-rest/wiki/Timers-and-do-not-disturb),
  [firmware updates](https://github.com/devRoemer/hass-valetudo-rest/wiki/Firmware-updates)
- **Reference:** [actions](https://github.com/devRoemer/hass-valetudo-rest/wiki/Actions),
  [options and authentication](https://github.com/devRoemer/hass-valetudo-rest/wiki/Options-and-authentication),
  [how it works](https://github.com/devRoemer/hass-valetudo-rest/wiki/How-it-works),
  [troubleshooting](https://github.com/devRoemer/hass-valetudo-rest/wiki/Troubleshooting)

## Support

- **Questions and ideas:** [Discussions](https://github.com/devRoemer/hass-valetudo-rest/discussions)
- **Bugs:** [open an issue](https://github.com/devRoemer/hass-valetudo-rest/issues/new/choose) with the
  integration's diagnostics (*Settings → Devices & services → Valetudo (REST) → ⋮ → Download diagnostics*)

This is a community integration. It is not part of Valetudo and not supported by the Valetudo project.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md): every change comes with tests.

```bash
pip install -r requirements_test.txt
pytest --cov=custom_components/valetudo_rest --cov-branch
VALETUDO_HOST=192.168.x.y pytest tests/test_live.py   # read-only checks against a real robot
```

## License

Apache 2.0. `map_utils.py` and `res/icons.js` are taken from
[Hypfer/hass-valetudo](https://github.com/Hypfer/hass-valetudo) (Apache 2.0).
