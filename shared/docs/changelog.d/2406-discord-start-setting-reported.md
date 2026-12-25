- **A Discord bot that cannot start for a missing setting now says why.** Without the deployment's Discord bot token,
  or without the voice channel's id, the bot ended without a report, and the meeting failed later without a reason.
  It now reports the meeting as failed at once: a missing token as a join failure of the deployment, a missing
  channel as a request that cannot be carried out.
