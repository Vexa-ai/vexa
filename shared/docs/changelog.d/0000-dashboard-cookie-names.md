- **The dashboard signs in under its configured cookie names everywhere.** With
  `VEXA_AUTH_COOKIE_NAME` or `VEXA_USER_INFO_COOKIE_NAME` set, a magic link or an OAuth sign-in
  still wrote `vexa-token`, which nothing read, so the user came back to the sign-in page; logout
  left the session in place and agent chat got no token.
