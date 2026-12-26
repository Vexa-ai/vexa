# signin.v1 — who may sign in, and who may become the administrator

The internal wire between a client's sign-in server and admin-api, which holds every
input and decides (`signin/admission.py` and `signin/claim_code.py` in `meetings/identity/vexa_identity/`). The client asks and obeys; it holds
no list of its own. Internal tier only (`X-Internal-Secret`), except the `/admin/` routes, which take the admin key, and
`POST /connect`, which takes a raw ID token and no secret.

| Route | Request | Response |
|---|---|---|
| `POST /internal/signin-admission` | `SigninAdmissionRequest` | `SigninAdmissionResponse` |
| `POST /admin/signin-admission` (admin key) | `NewAccountRequest` | `NewAccountAnswer`: may a new account be made for this address, and is a sign-in list set; it does not tell whether the address has an account |
| `POST /internal/bootstrap-admin` | `AdminClaimRequest` | `AdminClaimResponse` |
| `POST /internal/admin-claim/check` | `ClaimCodeCheckRequest` | `ClaimCodeCheckResponse` |
| `GET /internal/instance` | — | `InstanceState` |
| `POST /internal/signin-links/redeem` | `SigninLinkRedeemRequest` | `SigninLinkRedeemResponse` (200, the first time); `409` already redeemed or expired; `503` the record could not be written |
| `POST /admin/signin-links/redeem` (admin key) | `SigninLinkRedeemRequest` | the same answers from the same record |
| `POST /internal/rate/take`, `POST /admin/rate/take` (admin key) | `RateTakeRequest` | `RateTakeResponse`: one count for both; `503` the store cannot answer, and the caller goes by its own count |
| `PUT /internal/users/{id}/provider-subject`, `PUT /admin/users/{id}/provider-subject` (admin key) | `ProviderSubjectBindRequest` | `ProviderSubjectBindResponse` (200), one record for both; `409` the account is bound to another identity of that provider; `404` unknown account |
| `POST /connect` | `ConnectRequest` | `ConnectResponse` (200); `401` the token did not verify or its email is not verified; `429` too many connects for one sign-in; `403` not admitted; `409` the account is bound to another identity of that provider |

**The reason vocabularies are the contract.** `AdmittedReason`, `RefusedReason` and `ClaimReason`
are generated into `meetings/identity/vexa_identity/signin/wire.py` by `gen.mjs`, so the service does not spell a reason
itself. A reason added here reaches it
on the next `node gen.mjs`; a generated file that no longer matches fails `validate.mjs --check`
(gate:schema). admin-api serves the shapes as pydantic models, so a reason the schema does not know
fails the response instead of being read as a refusal.

`SigninAdmissionResponse` is `admitted: true` with an admission reason, or `admitted: false` with
`not-allowed` — one refusal reason on purpose: the answer must not tell a caller which list an
address is missing from. A caller admits only on a body that conforms and says `admitted: true`.

Validate: `node validate.mjs --check`. Sealed in `meetings/shared/checks/seals/contracts.json` (gate:contract-version):
additive changes re-seal, breaking ones go to `signin.v2`.

_Governed by `shared/docs/docs/governance/architecture.mdx` (P1–P12). This folder owns one concern; its public surface is its `index`/contract; it may depend only on what the dependency-rules allow._
