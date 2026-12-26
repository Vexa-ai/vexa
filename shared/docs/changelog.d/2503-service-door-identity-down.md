- **The gateway's service door answers 503 while identity is down.** A call from the flows engine made while the
  identity service was restarting or unreachable was answered 403 (`subject_unknown`, or
  `subject_ticket_refused` for a ticket that names an address), as if the person did not exist, so a step such as
  a mail invite's bot dispatch could be dropped as final; it is now 503 `identity_unavailable`, which may be
  tried again.
