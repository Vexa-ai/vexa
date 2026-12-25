- **The credential broker can keep a person's own LiveKit server for Calls, switched off by default.** With
  `VEXA_CONNECTIONS_LIVEKIT_SERVERS=on` and the bots role's key, `POST /api/internal/livekit-server` saves a person's server,
  shows it without its secret, deletes it, and signs a listener's token for one room that hears, publishes nothing and is
  seen among the participants. The key pair is never answered. Update the credential broker before the Meeting API that
  calls this route.
