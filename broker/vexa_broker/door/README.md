# door: who asks, and why something is not done.

Every signed route is decided here. `assertion.py` is a copy the repository holds byte for byte to its canonical file; `identity_token.py` keeps what the broker uses of its own, and verifies a second form beside it.

| File | What it holds |
|---|---|
| `assertion.py` | the signed assertion of a caller: signer and verifier; a copy of `broker/contracts/credential-broker.v1/assertion.py` |
| `identity_token.py` | the gateway's signed identity of a person, verified with its public key |
| `pq_sig.py` | the post-quantum signature beside the ordinary one |
| `signed.py` | what the doors share whose every call is signed in itself: `/request`, `/stream`, `/bytes`, `/own`, `/held/*` |
| `refusals.py` | refused or failed, as one word and one sentence |
