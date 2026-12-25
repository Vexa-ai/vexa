- **An address with surrounding spaces finds its account.** `POST /admin/users` (and every lookup by
  address) now trims the address as it is stored, so ` anna@acme.test ` answers the existing account
  `anna@acme.test` instead of a 500.
