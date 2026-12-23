# settings_check

A service's settings checked before it starts, and what its health answer says of them.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `check.py` | the declaration held against the environment: what stops a start, and the state of each capability |
| `probes.py` | one cheap live check that a setting really works |

**How a service uses it:** `SettingsCheck(path to its config.v1.json)`, then `preflight()` before it opens a port
and `capability_health()` in its health answer. The shape of the declaration is the contract `config.v1`.
