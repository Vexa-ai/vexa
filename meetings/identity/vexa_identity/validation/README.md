# validation

Validation: the one place a credential is checked, behind `POST /internal/validate`.

| File | Why it exists |
|---|---|
| `delegation_revocation.py` | is this delegation token still held live by its minter? |
| `doors.py` | `POST /internal/validate`: a bearer in, the identity it names out, and a refusal on any doubt |
| `tests/` | the tests of this folder |
