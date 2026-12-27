- **The gateway holds every request body to 1 MiB.** A larger one is answered `413`, whatever its `Content-Type`.
  The files sent to `POST /meetings/import`, `POST /meetings/upload` and `POST /meetings/{id}/export` keep their own,
  larger limits.
