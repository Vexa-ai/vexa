- **An address with surrounding spaces finds its account.** `POST /admin/users` (and every lookup by
  address) now trims the address as it is stored, so ` anna@acme.com ` answers the existing account
  `anna@acme.com` instead of a 500.
