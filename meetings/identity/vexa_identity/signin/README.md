# signin

Who may sign in, and who is the administrator.

The routes that ask these rules are in `app.py`, but for `connect.py`, which holds its own.

| File | Why it exists |
|---|---|
| `admin_account.py` | the administrator account and what it alone controls |
| `admin_claim.py` | has the instance an administrator; claiming and releasing the role |
| `admission.py` | the rule: may this address sign in, and why |
| `allowed_now.py` | the allow-list in force now: what the deployment set plus what the administrator typed |
| `claim_code.py` | the one-time code that proves the claimant can read the server's log |
| `connect.py` | POST /connect: a verified sign-in elsewhere gets its user and that user's own key, once |
| `doors.py` | instance state, admission, the claim, release, the binding to a provider's identity |
| `idp_tokens.py` | a provider's ID token, verified against the issuer's keys |
| `links.py` | an emailed link signs in once |
| `provider_subjects.py` | an account stays bound to the provider identity that first signed in to it |
| `tests/` | the tests of this folder |
| `wire.py` | GENERATED from meetings/shared/contracts/signin.v1/signin.schema.json by gen.mjs — DO NOT EDIT |
