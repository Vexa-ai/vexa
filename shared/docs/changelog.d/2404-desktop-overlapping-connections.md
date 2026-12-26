- **Desktop: an old connection that closes late no longer ends the new one.** When a reconnect opened before the old
  connection had closed, the old close finished the new recording early, mixed the two connections' recording chunks
  into one file that might not play, and marked the meeting completed while it still ran. Each connection now assembles
  its own recording, and only the newest connection of a meeting marks it completed.
