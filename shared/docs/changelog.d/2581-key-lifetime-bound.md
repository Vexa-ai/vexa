- **Minting a key with a lifetime no date can hold answers 422, not 500.** An `expires_in` on
  `POST /admin/users/{id}/tokens`, in the body or in the query, that ends past the last date an
  expiry can hold is refused with 422 and nothing is written. Every shorter lifetime mints as before;
  leave `expires_in` out for a key with no end.
