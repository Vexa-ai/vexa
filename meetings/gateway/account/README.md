# Optional hosted account routes

`routes.v1.json` declares the `/account/*` routes the gateway fronts for a hosted deployment's
account page. This folder holds no service: the routes are served by the hosted web app.

## When the routes exist

The gateway registers these rows only when the deployment sets `ACCOUNT_API_URL` (the hosted web
app). A self-hosted deployment has no billing, never sets it, and `/account/*` answers 404.

## What the gateway fronts

Reads of the caller's own account: balance, billing state, history (and one period as CSV), usage,
spend cap, bot balance and API key list; and `POST /account/checkout-url`, which returns a Stripe
Checkout session to add funds. Nothing on these routes charges, changes a cap or auto top-up, or
makes or revokes a key; money moves only on Stripe's own pages. The billing portal is not fronted.

## How a request is forwarded

The gateway authenticates the caller, then forwards each literal row (there is no catch-all) to the
web app's `/api/internal/gateway/account/*` with its signed identity header and a token whose
audience is `account`. The raw API key and cookie are not forwarded. The web app verifies the
signature and keys the account on the token's subject. No row admits a worker's delegation token
or a shared caller: an account belongs to one person.
