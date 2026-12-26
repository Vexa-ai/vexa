# vexa_auth/runtime_signature

The signature on every event the Runtime sends. The Runtime signs, the Meeting API checks, and both call
this one file, so they cannot come to disagree.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `signature.py` | the header, its secret's setting name, the signer and the check |

The secret is `RUNTIME_CALLBACK_SECRET`, the same value on both sides. It is not the token that lets a
caller start workloads: whoever can check an event need not be able to start one.

The key and the signed bytes are those of earlier releases, which took the secret from `RUNTIME_API_TOKEN`. An
upgrade may give `RUNTIME_CALLBACK_SECRET` that same value: every signature is then unchanged, and nothing refuses
the two being equal.
