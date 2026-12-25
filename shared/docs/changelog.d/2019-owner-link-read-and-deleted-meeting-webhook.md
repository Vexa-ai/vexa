- **An owner who deleted the newest meeting on a link reads the one before it as their own.** A read by link
  passes over a deleted meeting for the owner as it does for everyone the meeting was shared with, and the
  signal route's notes and listener now act on that meeting for its owner. `410` still answers when every
  meeting on the link they may read was deleted.
- **No webhook is sent from a deleted meeting.** A deleted meeting keeps its webhook address but not its
  signing key, so a status change sent after the deletion went out unsigned. It is not sent now. The webhook of
  the meeting's own end is sent, signed, as before.
