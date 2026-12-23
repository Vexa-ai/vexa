# vexa_auth

A library with no database: what one service signs and another checks. Each rule is written once and both
sides import it.

| Part | Why it exists |
|---|---|
| `__init__.py` | the door |
| [gateway_identity/](gateway_identity/README.md) | who the Gateway says the caller is |
| [runtime_signature/](runtime_signature/README.md) | an event really came from the Runtime |
| [subject_ticket/](subject_ticket/README.md) | a person's own event caused this call; used only beside the separate flows engine |
| `headers.py` | header names two services must spell the same way |
| `tests/` | the tests of this folder |

It opens no database, reads no setting and calls nobody.
