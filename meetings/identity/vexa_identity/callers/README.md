# callers

Who is calling the service: the operator, a person, or another service.

A route takes the check it needs from here and from nowhere else.

| File | Why it exists |
|---|---|
| `admin_key.py` | the operator's key |
| `internal_secret.py` | another service of the same deployment |
| `person_key.py` | a person calling for themselves: their own key or session in `X-API-Key`, or a worker's delegation token acting for them |
| `tests/` | the tests of this folder |
