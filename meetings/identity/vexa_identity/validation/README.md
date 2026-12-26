# validation

Validation: the one place a credential is checked, behind `POST /internal/validate`.

| File | Why it exists |
|---|---|
| `answer.py` | `ValidatedIdentity`, the declared answer of `/internal/validate`, and the request that asks for it |
| `api_keys.py` | checking an API key or a session: the account behind it, its scopes, and whether it is an admin |
| `delegation_revocation.py` | is this delegation token still held live by its minter? |
| `delegation_tokens.py` | checking a worker's delegation token: who the worker acts for, and the ceiling its dispatch was granted |
| `doors.py` | `POST /internal/validate`: a bearer in, the identity it names out, and a refusal on any doubt |
| `tests/` | the tests of this folder |
