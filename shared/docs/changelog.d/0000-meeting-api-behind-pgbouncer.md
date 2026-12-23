- **meeting-api connects through PgBouncer.** It asked for its planner setting in the connection's
  startup packet, which PgBouncer refuses (`unsupported startup parameter`), so with the chart's
  `pgbouncer.enabled` it could not reach the database. It now sets it once the connection is open.
