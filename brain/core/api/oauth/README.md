# oauth

The OAuth server an agent signs in through: authorisation, clients and tokens.

| File | What |
|---|---|
| `auth.py` | the sign-in of an agent's client: discovery, the consent page and the way back (OAuth 2.1 with PKCE, as MCP asks) |
| `clients.py` | who may ask for a connector's sign-in: registered clients, and clients named by their own document |
| `tokens.py` | the connector's codes and tokens: sealed, opened, used once and revoked |
