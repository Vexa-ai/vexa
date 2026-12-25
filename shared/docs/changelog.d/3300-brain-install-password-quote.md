- **The Brain's installer takes an application password that holds a quote.** `core/install.sh` with `CORE_APP_PASSWORD` set
  stopped after the database was made when the password held a `'`; it now sets the password exactly as given.
