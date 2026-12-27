- **A key's lifetime is at least one second.** `POST /admin/users/{id}/tokens` answers `422` to an `expires_in` of 0 or
  less, in the body and in the query, and writes nothing. Leave `expires_in` out for a key with no end.
