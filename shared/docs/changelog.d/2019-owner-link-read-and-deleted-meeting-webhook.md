- **The signal route's notes and listener act for the owner on the meeting before a deleted one.** When the
  newest meeting on a link was deleted, a read by the link already answered the owner with the meeting before
  it, but did not count them as its owner there. It does now. `410` still answers when every meeting on the
  link they may read was deleted.
- **No new status change is sent from a deleted meeting's row.** Such a row keeps its webhook address but not
  its signing key, so a status change sent from it after the deletion went out unsigned. It is not sent now. The
  webhook of the meeting's own end is sent, signed, as before, and a send queued before the deletion may still
  be retried.
