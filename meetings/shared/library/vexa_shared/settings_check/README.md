# settings_check

A service's settings checked before it starts, and what its health answer says of them.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `check.py` | the declaration held against the environment: what stops a start, and the state of each capability |
| `values.py` | a setting's text read as a whole number, a number, a switch, an address or one of a few words |
| `probes.py` | one cheap live check that a setting really works |

**How a service uses it:** `SettingsCheck(path to its config.v1.json)`, then `preflight()` before it opens a port
and `capability_health()` in its health answer. The shape of the declaration is the contract `config.v1`.

**What stops a start:** a setting that must be set and is not, a published placeholder, and a set value that its
declared `type`, `minimum` or `maximum` does not allow, or that is none of the words the service lists for it
(`SettingsCheck(…, words={"MODE": ("keep", "drop")})`, taken in any letter case). One message names all of them and quotes no value.

**What only warns:** a value listed in `former_values`, which an earlier release read in its own way and which
still means what it meant there, whatever `type` would make of it (one that meant the default stops the start where the
setting is required, since it has none); and a name that looks like a misspelt setting.

A yes/no setting's former values hold in any case: `yes` listed is `YES` too. Only `true` and `false` themselves
are matched as they are written, so `TRUE` listed leaves `true` alone.

**What a live check never does:** it sends the key to no other host than the one that was set, and a reason shows
of an address only scheme, host and path. It passes only
where the bot's own request would get through. Like the bot it repeats a 307 or 308 with the same body and headers, at
most 20 times, when the next address has the same scheme, host and port, or goes from http to https on the same host
with the usual port on both sides. In that second case the key is not carried along, so that only a 2xx answer passes
there. Another host, another port, and a 301, 302 or 303 are not followed and fail the check. After such a failure the
routine refresh sends audio again, within a minute and never the model list, until audio has passed; an answer that
never comes does not lift the fault. The fault is shown (`redirected`) and is none of `CONFIG_FAULT_KINDS`: a bot's
start is not refused for it.

**What reads it at runtime:** `capability_state("stt")` gives a capability's state, a bot's start reads
`cached_probe_verdict("stt")` to refuse a bot whose speech setting is known to be wrong, and `capability_health()`
feeds the health answer. `missing_capability_keys` names the keys a capability lacks; nothing outside the tests calls
it.

**The contract's own copy:** `meetings/shared/contracts/config.v1/preflight.py` holds the same rules for a
meeting service that cannot import this library, which vendors it verbatim as `config_preflight.py`;
`gate:config-contract` holds such a copy byte-equal; the credential broker carries it. This library is ahead of
that file in places: `shared/checks/tree/library_copies.py` compares only the top-level functions, classes and
constants both define. Two rules are here alone: a fault found by sending audio is not lifted by a refresh of
the model list, and while a fault stands it is checked again within `FAULT_RECHECK_S`. A service on the contract's
copy keeps a speech verdict by the older rules.
The brain broker's `config_preflight.py` is a copy kept by hand, which no check holds equal and which differs.

**Reading a setting:** `integer`, `number`, `boolean` and `text` take the key and its default and read the value as
the check at the start did.
