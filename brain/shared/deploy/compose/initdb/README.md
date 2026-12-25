# initdb

What PostgreSQL runs once, on the first start of an empty data volume of the Compose install: `10-brain.sh` makes the database
`state` and its one login, `core_app`, which alone may connect to it. The password is read from the file the install made, so it is
in no command line.
