- **Brain: reading records by key answers every key asked.** `GET /v1/nodes?key=…&key=…` with two keys that name the same
  record (an alias and the record's own key) answered for only one of them, so a caller waiting for both never got the other.
  Each key now gets its own entry, carrying that key; the record is read once.
