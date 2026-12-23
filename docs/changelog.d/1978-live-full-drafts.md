- **Live drafts can stay in place (off by default).** Set `VEXA_LIVE_FULL_DRAFTS=true` on meeting-api and
  every live `transcript` frame lists the speaker's complete set of open drafts in `pending`, with an
  updated frame after a draft is withdrawn. A client that replaces a speaker's drafts with `pending` then
  no longer flips between unrelated phrases. Off, `pending` carries only the drafts that changed.
