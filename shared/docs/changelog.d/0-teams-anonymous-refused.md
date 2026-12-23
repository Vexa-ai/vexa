- **A Teams meeting that takes no anonymous guests is reported at once.** The bot no longer waits in a lobby that does not
  exist: the run ends as `awaiting_admission_rejected`, with a reason that starts with `teams_anonymous_join_refused`.
