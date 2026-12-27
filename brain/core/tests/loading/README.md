# loading

The files of [`core/sql`](../../sql/README.md) make a brain, and move an older one.

```
loading/
  README.md               this page
  files.py                every file is listed once, and the ledger ends at today's files; needs no database
  api_may.py              api_may.json is what the database grants the API, and each example in it is true
  company.py              the invented company the tests stand on loads through the rules and is the one recorded
  steps.py                a brain that moved step by step is the same as a new one, and what people had is still there
  undos.py                every way back gives back the schema of the step before, but what it names it leaves on purpose
  install_password.sh     install.sh sets core_app's password as given, quotes and backslashes included; needs a server with no brain at PGURL
  brain-at-118.sql.gz     an empty brain at step 118: where steps.py starts
```
