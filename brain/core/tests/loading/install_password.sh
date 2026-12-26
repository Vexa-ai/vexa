#!/bin/bash
# core/install.sh sets core_app's password as given, whatever characters it holds: a quote, a backslash and a dollar sign included,
# and also where the database reads backslashes as escapes (standard_conforming_strings off).
#   PGURL=<a superuser's connection string to a server that holds no brain> core/tests/loading/install_password.sh
# core_app is a login of the whole server, so the test refuses a server where it exists already. It makes the database
# install_password, checks core_app's stored password against the one given, and drops the database and the brain's logins again.
# It is not in runner/tests: the runner's server holds a brain.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
base=${PGURL:?PGURL: a superuser connection to a server that holds no brain}
db=${base%/*}/install_password
err=$(mktemp)
ok=0; bad=0
check() { if [ "$2" = 0 ]; then echo "ok   $1"; ok=$((ok + 1)); else echo "FAIL $1"; bad=$((bad + 1)); fi; }

if [ "$(psql -X -q -d "$base" -At -c "SELECT count(*) FROM pg_roles WHERE rolname IN ('core_owner', 'core_app', 'core_rec', 'core_verify')")" != 0 ]; then
    echo "this server holds a brain's logins already: run the test on a server that holds no brain"; exit 2
fi
psql -X -q -d "$base" -c 'CREATE DATABASE install_password' -c 'ALTER DATABASE install_password SET standard_conforming_strings = off' >/dev/null || exit 1
pw="it's a \\ and \$x"
BOOTSTRAP_FIXTURE=1 CORE_APP_PASSWORD=$pw "$here/../../install.sh" "$db" >/dev/null 2>"$err"
check "the install ends with a quote and a backslash in the password" $?
# a test server may trust every sign-in from its own host, so the stored SCRAM verifier is checked against the password instead
stored=$(psql -X -q -d "$base" -At -c "SELECT rolpassword FROM pg_authid WHERE rolname = 'core_app'")
PW=$pw STORED=$stored python3 -c '
import base64, hashlib, hmac, os, sys
kind, rest = os.environ["STORED"].split("$", 1); it_salt, keys = rest.split("$"); it, salt = it_salt.split(":"); stored_key = keys.split(":")[0]
salted = hashlib.pbkdf2_hmac("sha256", os.environ["PW"].encode(), base64.b64decode(salt), int(it))
mine = hashlib.sha256(hmac.new(salted, b"Client Key", "sha256").digest()).digest()
sys.exit(0 if kind == "SCRAM-SHA-256" and hmac.compare_digest(mine, base64.b64decode(stored_key)) else 1)' 2>/dev/null
check "core_app's password is exactly the one given" $?
[ "$bad" = 0 ] || { echo "what the install said:"; tail -5 "$err"; }
rm -f "$err"
psql -X -q -d "$base" -c 'DROP DATABASE install_password' -c 'DROP ROLE IF EXISTS core_app, core_verify, core_rec, core_owner' >/dev/null

echo "install: core_app's password $ok/$((ok + bad))"
[ "$bad" = 0 ]
