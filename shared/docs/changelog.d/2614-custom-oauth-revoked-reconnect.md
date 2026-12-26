- **A custom OAuth connection whose refresh token was revoked asks for a reconnect.** When the
  service's token endpoint refuses a refresh with `invalid_grant`, a call now answers "Authorization
  expired; reconnect" with reason `reconnect_required`, instead of telling the person to check the
  application's credentials. Other refusals keep that sentence.
