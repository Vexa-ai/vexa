- **A socket relayed by the gateway closes with 4502 when meeting-api refuses its upgrade.** A self-hosted Jitsi server's
  sockets, and voice-note sockets, used to end with 1011 and an error in the gateway's log when meeting-api answered the
  upgrade with an HTTP status (for example a meeting-api without the Jitsi route). They now close with 4502, as when
  meeting-api cannot be reached, and the gateway's log line carries the status meeting-api answered.
