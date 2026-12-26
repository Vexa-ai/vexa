# Identity

Identity answers two questions for every other service: who is this caller, and what may they do.

## Why it exists

Without Identity, every service would keep its own table of keys and its own idea of who a person is.
Here there is one place that knows accounts and their API keys, one rule for who may sign in, and one
route, `POST /internal/validate`, that checks a credential. The Gateway asks that route for every
request, so no other service holds a key table.

The folder holds two packages:

- `vexa_identity` is the running service. It owns the database tables and every route.
- `vexa_auth` is a library with no database: every signature one service makes and another checks. The
  Gateway, the Runtime and the Meeting API still carry their own copies of this code until they import it.

## How it works

1. A client calls the Gateway with a key or a token. The Gateway hands it to `POST /internal/validate`.
2. An API key or a browser session is found by the hash of what was presented. A delegation token (a
   short-lived token that lets a program act for one person) is verified by its signature, and refused
   unless the service that made it still holds it live. On any doubt the answer is a refusal.
3. The answer goes back in one declared shape: the account, its scopes, whether it is the administrator.
   The Gateway signs it into a header and forwards the request.
4. The Meeting API checks the signed header. It holds only the public key, so it can check the
   signature and cannot make one.
5. When a person signs in with Google or Microsoft, the raw ID token is checked against the provider's
   published keys. The admission rule says whether this address may sign in, and then the account is
   found or created.
6. A person's settings, webhook, calendar connections, model and transcription choices, photo and
   public profile are kept here. Other services read them by account id.
7. The rows are in Postgres. The service brings the tables up to date at start, adding what is missing.

## The tree

```
meetings/identity/
├── vexa_identity/     the running service; its README names every file
├── vexa_auth/         the library: what one service signs and another checks
├── admin_api/         the command names of earlier releases, each starting the same module of vexa_identity
├── routes.v1.json     the rows the Gateway serves for Identity: /user/* and /connect
├── doubles/           small images that more than one test uses
├── tests/             what proves the service as a whole
├── identity-core/     an earlier library that no service imports
├── conftest.py        starts Postgres and Valkey for the tests that need them
└── Dockerfile         the image; it is made from the root of the repository
```

Inside the service, a file named for a noun holds the rules and a file ending in `doors.py` holds the
routes that serve them. Five files hold both: `accounts/sessions.py`, `membership/principals.py`,
`membership/workspace_registry.py`, `signin/links.py` and `signin/connect.py`. The tests of a folder's files lie in its own `tests/` subfolder.

## Doors and seams

| Direction | The other side | By which contract |
|---|---|---|
| in | The Gateway and other services ask who a key or token belongs to: `POST /internal/validate` | [`identity.v1`](../shared/contracts/identity.v1); a delegation token follows [`delegation.v1`](../shared/contracts/delegation.v1) |
| in | The Gateway forwards a person's own routes (`/user/...`) and `POST /connect` | the rows of `routes.v1.json` |
| in | Sign-in pages ask before anyone is created: admission (`POST /admin/signin-admission` answers a caller with the admin key, and only about a new account), the administrator claim, one-time links, how often one may be asked for, and the binding to a provider's identity (all three also with the admin key) | [`signin.v1`](../shared/contracts/signin.v1) |
| in | The Meeting API reads an account's limits and bot settings before a bot starts, and calendar connections for its calendar sync: `/internal/...` | the internal secret guards it |
| in | Other services read and set the deployment-wide defaults: `GET` and `PUT /internal/settings/{key}` | the internal secret guards it |
| in | The operator creates, changes and deletes users and keys: `/admin/...` | the operator's key guards it |
| in | The MCP service reads the settings tools Identity offers: `GET /.well-known/mcp-tools.json` | `vexa_identity/mcp.tools.v1.json` |
| out | The Meeting API erases what it stores for a person before their account is deleted | `POST /internal/users/{id}/erase` |
| out, optional | An events service: a new person finished onboarding (`onboarding.completed`) | the address in `VEXA_FLOWS_API_URL`; nothing is sent when it is empty |
| out | Sign-in providers: their published keys, to check an ID token | OpenID Connect |
| out | Postgres: every table of the service, the meeting tables included | [`vexa_identity/schema/`](vexa_identity/schema/README.md) |
| out | Valkey: which one-time links were used, the sign-in rate budget, which delegation tokens are still live | the key names in `signin/links.py` and `validation/delegation_revocation.py` |
| out | S3: the bytes of a person's photo | `person/photo/storage.py` |

## What it does not do

- It does not route or forward requests, and it does not sign the identity header. The Gateway does both.
- It does not enforce bot limits. It states the values; the Meeting API decides what they mean.
- It does not check emailed sign-in links. It only records that a link was used once.
- It has no developer mode: an internal route without the internal secret is refused on every deployment.
- It finds a key by its hash, but the values of keys stay stored until the operator runs
  `python -m admin_api.erase_key_values`, which has no way back
  ([MIGRATION-0013](vexa_identity/schema/MIGRATION-0013-token-hash.md)).

## Run and check it alone

```bash
cd meetings/identity
python -m vexa_identity            # start the service
python -m vexa_identity.migrate    # bring the tables up to date once, then exit
uv run pytest -q                   # the tests; those that need Postgres and Valkey are skipped without Docker
```

`python -m admin_api` and `python -m admin_api.migrate` do the same.
