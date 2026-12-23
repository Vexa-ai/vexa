- **A scope refusal says what is missing (#1350).** The gateway's `403 Insufficient scope for this endpoint`
  now also carries `required`, the scopes the route takes, and `granted`, the scopes of the key.
