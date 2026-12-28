# loading

The files of [`core/sql`](../../sql/README.md) make a brain, and move an older one.

```
loading/
  README.md               this page
  files.py                every file is listed once, and the ledger ends at today's files; needs no database
  api_may.py              api_may.json is what the database grants the API, and each example in it is true
  company.py              the invented company the tests stand on loads through the rules and is the one recorded
  carry.py                an older brain carried into a new database: every check 0, the same rows, the older one as it was
  install_password.sh     install.sh sets core_app's password as given, quotes and backslashes included; needs a server with no brain at PGURL
```
