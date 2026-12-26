- **A self-hosted Jitsi room whose automatic start was refused is started when its bridge connects again.** Before,
  a start refused once (the owner's limits could not be read, or no bot was free) left that conference without a
  meeting for up to a day. A start that failed after its meeting was written, a meeting stopped while it started,
  and a host on the block list are not tried again.
