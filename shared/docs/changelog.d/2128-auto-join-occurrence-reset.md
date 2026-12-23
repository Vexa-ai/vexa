- **A failed auto-join no longer marks the next occurrence (#2128).** When calendar sync moves a meeting's
  row to another occurrence (the next one of a series, or a start moved past the 5-minute occurrence
  match), it now clears `auto_join_error`, `auto_join_last_attempt` and
  `auto_join_next_retry` left by the previous one; a start nudged within the occurrence match keeps
  them. See [Auto-join](/api/meetings#auto-join).
