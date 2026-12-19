# Contributing

Thanks for helping. This integration maps Valetudo's REST API onto Home Assistant entities. Please keep two rules:

- **Only what the robot reports.** An entity exists only when the robot has the capability (or the state attribute)
  behind it. Values of selects come from the robot (`/properties`, `/presets`), not from a fixed list.
- **Generic Valetudo, not one robot.** Build from Valetudo's API and source code
  ([Hypfer/Valetudo](https://github.com/Hypfer/Valetudo), `backend/lib/core/capabilities` and
  `backend/lib/webserver/capabilityRouters`), not from what one model happens to answer.

## Every change is tested

A pull request is merged only when CI is green, and it brings the tests for what it changes:

| You change… | Add or update… |
|---|---|
| a bug | a test that fails without your fix |
| a new capability or entity | the capability in `tests/fake_valetudo.py` (GET, PUT and its validation as in Valetudo's router), a test for the request that reaches the robot and the state in HA, and a test that a robot without the capability gets no entity |
| polling, SSE, the coordinator | `tests/test_sse_push.py`, `tests/test_coordinator.py` or `tests/test_edge_cases.py` |
| config, reauth, reconfigure or options flow | `tests/test_config_flow.py` |
| an action (service) | `tests/test_camera_services.py` or `tests/test_features.py`, including the error paths |
| map rendering, the PNG chunk, map utils | `tests/test_unit.py` |
| translations | `strings.json` and `translations/en.json` (same content), and the same key in every other `translations/*.json` (German is maintained by hand; the other languages started as machine translations, corrections welcome) |
| robot error messages (a newer Valetudo) | run `python scripts/generate_error_messages.py /path/to/Valetudo`, then add the texts it lists to the other `translations/*.json` |
| an error shown to the user | `raise HomeAssistantError(translation_domain=DOMAIN, translation_key=...)` (or `ServiceValidationError` for wrong input) with the text under `exceptions` in every translation file, never an English f-string |
| an entity's icon | `icons.json` under its translation key (only `mdi:` icons, hassfest checks it); only an entity without a translation key sets `_attr_icon`, and the preset selects return their `valetudo:` state icons themselves |
| something users see | the wiki page that describes it |

More rules:

- **The fake robot answers like Valetudo.** Request bodies, answers and error codes follow Valetudo's routers. When
  in doubt, check the real API on a robot (`/swagger/` on the robot) and the Valetudo source.
- **Times are UTC in Valetudo.** Do-not-disturb and timers are stored in UTC and shown in HA's time zone. Tests that
  check times use the `kolkata` fixture (UTC+5:30, no daylight saving time).
- **No waiting on wall-clock time.** Tests patch intervals (`POLL`, `FALLBACK_STATE_INTERVAL`, timeouts) instead of
  sleeping. Use `settle()` from `tests/conftest.py`, not `async_block_till_done(wait_background_tasks=True)`: the
  SSE loops never finish.
- **One command at a time.** Platforms that send commands have `PARALLEL_UPDATES = 1`, read-only platforms `0`.
- **Minimum Home Assistant version** is in `hacs.json`. Do not use an HA API that is newer without raising it.

## Running the tests

```bash
pip install -r requirements_test.txt
pytest --cov=custom_components/valetudo_rest --cov-branch
```

`tests/test_live.py` runs read-only checks (GET requests only) against a real robot:

```bash
VALETUDO_HOST=192.168.x.y pytest tests/test_live.py
```

## The test layers

- **Integration tests** (`tests/test_*.py` except the two below): Home Assistant with the integration, against the
  fake robot in `tests/fake_valetudo.py`. The fake is a local HTTP server with the REST API, both SSE streams and the
  updater state machine, and it records every request. Each feature is checked for the request that reaches the
  robot and for the state that ends up in Home Assistant.
- **Unit tests** (`tests/test_unit.py`, `tests/test_api_sse_parser.py`): API client, SSE parser, map rendering,
  the PNG chunk and the map helpers.
- **Live tests** (`tests/test_live.py`): skipped without `VALETUDO_HOST`.

## Documentation (wiki)

The documentation is in the [GitHub wiki](https://github.com/devRoemer/hass-valetudo-rest/wiki); the README is the
start page with the quick start.
