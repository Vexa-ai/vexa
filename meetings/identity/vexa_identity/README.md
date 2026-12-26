# vexa_identity

The running service. Three kinds of caller reach it: the operator with `X-Admin-API-Key`, a person with
`X-API-Key`, and another service of the same deployment with `X-Internal-Secret`.

| File | Why it exists |
|---|---|
| `app.py` | every route of the service, in the order they are matched; each line brings the routes of one folder |
| `boot_checks.py` | what is checked before the service serves: a malformed setting refuses the boot, a warning is logged |
| `__main__.py` | the start-up sequence: check the settings, open the database, bring the tables up to date, issue the administrator's claim code |
| `config.v1.json` | the declaration of every setting this service reads |
| `declared_settings.py` | the check of those settings before the start and their reader, taken from the shared library |
| `mcp.tools.v1.json` | the four settings tools it offers an agent; `mcp.tools.v1.openapi.json` is their schema |
| `allow_list.py` | a list of addresses and domains, and whether an address is on it |
| `token_scope.py` | the shape of a key and the scopes it can carry |
| `delegation.py` | the token a program presents while it acts for a person: the same file as in `meetings/shared/contracts/delegation.v1` |
| `db.py` | the database session, so a test can bring its own database |
| `logs.py` | the shared log under this service's name |
| `events.py` | tells an events service that a person finished onboarding, when one is configured |
| `migrate.py` | bring the tables up to date once, say whether every key has its hash, then exit |
| `erase_key_values.py` | operator's command: erase the stored values of keys, leaving their hashes; there is no way back |
| `prune_expired_keys.py` | operator's command: delete API keys that have already expired |
| `upgrade_from_0_10.py` | operator's command: report what a 0.10 database needs and, with `--apply`, add it |
| `callers/` | who is calling the service |
| `people/` | what every other folder may ask about an account: find it, show it with its credentials masked, and how a key is stored |
| `validation/` | `POST /internal/validate`: the one place a credential is checked |
| `accounts/` | users, their keys and their browser sessions, and the deletion of an account |
| `signin/` | who may sign in, and who is the administrator |
| `person/` | what one person sets for themselves: webhook, calendars, models, transcription, settings; `photo/` and `profile/` inside it |
| `deployment_settings/` | the deployment-wide defaults under a person's own choices |
| `membership/` | organisations, workspaces, rooms, and who belongs to them |
| `bot_limits/` | what Identity states to the Meeting API before a bot starts |
| `schema/` | the tables, and how a database reaches them: add what is missing, never drop |
