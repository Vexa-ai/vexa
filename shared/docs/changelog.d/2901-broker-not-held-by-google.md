- **A slow Google no longer holds up bots with saved accounts.** The credential broker held one lock for
  everything while it waited on Google (a token refresh, the consent callback, a draft, a calendar change, a
  custom OAuth call), so meeting-api's reads of saved bot accounts could time out and those bots failed to
  start. A call to a provider now waits only for other work on the same connection.
  everything while it waited on Google (a draft, a calendar change, a custom OAuth call, the consent
  callback, a token refresh), so meeting-api's reads of saved bot accounts could time out and those bots
  failed to start. A call to a provider now waits only for other work on the same connection.
