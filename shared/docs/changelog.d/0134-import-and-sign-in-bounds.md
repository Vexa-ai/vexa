- **Meeting import and restore are bounded.** An uploaded bundle is spooled to a temporary file, and
  recordings are checked as a stream instead of being held in memory. Each process reads at most two
  bundles at once and answers the next `429 busy` with `Retry-After`. See
  [Move a meeting](/how-to/move-a-meeting).
- **The bot-account sign-in browser stays on the platform's sign-in hosts.** A navigation anywhere
  else, including an internal service, `file://` or `chrome://`, is refused. A company identity
  provider can be added with `VEXA_BOT_SIGNIN_EXTRA_HOSTS`. See [Bot accounts](/minutes/bot-accounts).
