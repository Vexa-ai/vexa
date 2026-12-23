- **Zoom: a bot account that is signed out is reported as such.** When Zoom sends a bot's saved account to
  its sign-in page, the join ends within seconds as `auth_session_missing` with `signed_out` in the
  reason, instead of a missing join button minutes later.
