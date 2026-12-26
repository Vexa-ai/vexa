- **Vexa's own calls work with a connection pooler in transaction mode.** The lock on a call's room now ends with its
  database transaction. Before, behind PgBouncer it could stay held, and the room's link was then not renewed.
