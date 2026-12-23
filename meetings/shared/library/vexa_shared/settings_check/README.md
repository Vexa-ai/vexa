# settings_check

A service's settings checked before it starts, and what its health answer says of them.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `check.py` | the declaration held against the environment: what stops a start, and the state of each capability |
| `values.py` | a setting's text read as a whole number, a number, a switch or an address |
| `probes.py` | one cheap live check that a setting really works |

**How a service uses it:** `SettingsCheck(path to its config.v1.json)`, then `preflight()` before it opens a port
and `capability_health()` in its health answer. The shape of the declaration is the contract `config.v1`.

**What stops a start:** a setting that must be set and is not, a published placeholder, and a set value that its
declared `type`, `minimum` or `maximum` does not allow. One message names all of them and quotes no value.

**What only warns:** a value listed in `former_values`, with which an earlier release ran on the default and which
still means the default; and a name that looks like a misspelt setting.

**Reading a setting:** `integer`, `number`, `boolean` and `text` take the key and its default and read the value as
the check at the start did.
