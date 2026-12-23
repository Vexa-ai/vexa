- **Lite: signed-in bots can restore their session (#1199).** The Lite image now carries the `aws` CLI
  the bot restores its stored browser session with; without it every signed-in bot failed before it
  joined. Both images that run a bot now install the CLI only after checking AWS's signature on it.
  Provisioning the session and the bots' read-only storage account stay the operator's step on Lite. See
  [Authenticated bots](/authenticated-bots#availability-by-deployment-surface).
