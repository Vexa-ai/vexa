# Sign-in providers

One `.json` file per provider. The one here declares the provider this build signs people in with: its doors, its issuers and the
prefix of its settings.

## Adding providers

An operator adds more OpenID Connect providers in the settings, with no file here and no new image. None is added by default, and then
nothing changes. `BRAIN_SIGNIN_PROVIDERS` holds a JSON list (chart: `googleSignin.providers`, the same fields in camelCase, with
`clientSecret: {name, key}` in place of the file):

```json
[{"id": "acme", "name": "Acme ID", "issuer": "https://id.example.com",
  "auth_url": "https://id.example.com/authorize", "token_url": "https://id.example.com/token",
  "client_id": "brain", "secret_file": "/keys/signin/acme/client_secret", "domains": ["example.com"]}]
```

| field | |
|---|---|
| `id` | the name in `/api/auth/signin/<id>` and `/api/auth/callback/<id>`; register `<origin>/api/auth/callback/<id>` at the provider |
| `name` | what the button says |
| `issuer`, `auth_url`, `token_url` | from the provider's discovery document (`issuer`, `authorization_endpoint`, `token_endpoint`): https, no query |
| `client_id`, `secret_file` | this site's client there, and the file that holds its secret (sent in the body: `client_secret_post`) |
| `domains` | optional: only a verified address in exactly one of these domains is admitted, whatever the open sign-in mode |
| `domain_claim` | optional, with `domains`: a claim of the id token that must name the same domain |
| `scope` | optional: `openid email profile` when left out |

The declared provider's own client must be set too. Without `domains`, open sign-in (`BRAIN_OPEN_SIGNIN`) decides who is admitted; with
that off, the start is refused. In the `invited` mode the invite list names a person of an added provider by address, or by subject as
`<issuer> <subject>`. The id token must carry `email` with `email_verified: true` and one `aud`, the client id. The chart's network
policy opens port 443 to public addresses only, so a provider at a private address needs its own rule.

What holds for a person who signs in through an added provider:

- The person is that issuer's subject. The same address at two providers is two people, and nothing joins them: such a sign-in is not
  added to a person who has another one, and does not approve adding one.
- The state and the session name the provider and its issuer. They are refused through any other, and they end when it leaves the list.
- They have the rights of an open sign-up: never the allow-list, never a step-up to the operator's rights. The address is shown on
  their record, but is not attested to other services.
- The confirm origin and the MCP connector still sign in with the declared provider alone.

Add only a provider you trust to say who its people are: it decides which verified addresses it reports.

## Open sign-in and the lists

The allow-list and the domains (the provider's settings that end in `_ALLOW` and `_HD`) may both be empty only when `BRAIN_OPEN_SIGNIN` is `1`
(everyone) or `invited` (the invite list). With it off, an empty list refuses the start.

The JSON file here is the provider the Brain can be started with.
