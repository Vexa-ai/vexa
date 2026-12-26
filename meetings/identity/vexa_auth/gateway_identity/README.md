# vexa_auth/gateway_identity

The gateway's signed identity (gateway-identity.v1): the gateway signs who is calling with its
private key, and a service that holds only the public key believes `x-user-*` headers only when
that signature verifies.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: every name other code imports |
| `claims.py` | what an identity says: the claim-to-header table, the two refusal bodies, and the readers routes use |
| `keys.py` | the Ed25519 pair: load the half a role may hold, refuse published test keys, write a pair |
| `token.py` | sign and verify the `x-vexa-identity` header |
| `guard.py` | `IdentityGuard`, the middleware that admits or refuses a request |
| `cli.py` | the install-time `keygen` command |

The header follows the gateway-identity.v1 contract. The gateway and every service that checks the header
import this one folder, so there is one spelling of each claim.

To make the key pair at install time: `python -m vexa_auth.gateway_identity.cli keygen SIGNING PUBLIC`.
