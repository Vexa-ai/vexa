#!/usr/bin/env bash
# Make the database of a new brain: load the files of this folder in the order of `order`, then make its first records.
#
#   FIRST_OPERATOR_EMAIL=<address> core/sql/create-database.sh <empty database>
#   core/sql/create-database.sh --tables <empty database>   the tables and functions alone: for a test that brings its own first records
#   core/sql/create-database.sh --check                     every file is listed once and exists; needs no database
#   core/sql/create-database.sh --hash                      the hash of what would be loaded: `order` and the files it names
#
# <empty database> is a name or a connection string. PSQL is the psql to use, with its own arguments, when it is not the one on the PATH;
# it reads everything from its standard input, so it may run on another machine or in a container.
# CORE_APP_CONNECTIONS, CORE_APP_LOCK_WAIT and CORE_APP_TRANSACTION bound the application's login (logins.sql says the defaults).
# The login is a superuser, or an administrator of a managed server: logins.sql says what it must hold.
# The only installer. A brain made before the steps began again moves into a new database by `carry`; a later one by steps/.
set -euo pipefail
cd "$(dirname "$0")"

ADDRESS='^[A-Za-z0-9.!#$%&*+/=?^_`{|}~'"'"'-]{1,64}@[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$'

listed() { grep -v -e '^#' -e '^[[:space:]]*$' order; }

# Stops and names a file that `order` lacks, a line that names no file, or a line that stands twice.
every_file_is_listed() {
    local wrong
    wrong=$(diff <(listed | sort) <(find . -name '*.sql' ! -name first-operator.sql ! -path './steps/*' ! -path './carrying/*' | sed 's#^\./##' | sort)) || {
        printf 'order and the files differ (< only in order, > only on disk):\n%s\n' "$wrong" >&2
        return 1
    }
}

sha256() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
hash_of() { { echo order; listed; } | while read -r file; do sha256 "$file"; done | sha256 | cut -c1-16; }

run() { ${PSQL:-psql -X -q} -v ON_ERROR_STOP=1 -d "$database" "$@"; }

is_empty() { [ "$(echo "SELECT to_regclass('public.node') IS NULL;" | run -At)" = t ]; }

# Every file starts as the login that was given, whatever the file before it had become. The last name shown is the file that failed.
the_files() {
    local file
    while read -r file; do printf '\\echo loading %s\nRESET ROLE;\n' "$file"; cat "$file"; echo; done < <(listed)
    [ -n "$tables_only" ] || { printf '\\echo loading first-operator.sql\nRESET ROLE;\n'; cat first-operator.sql; }
}

# One transaction: a file that fails, or a wrong address, leaves the database as empty as it was.
make_brain() {
    local said
    said=$({ echo 'BEGIN;'; the_files; echo; echo 'SET ROLE core_owner; SELECT public.core_table_class_must(), public.core_timing_probes_make() \g /dev/null'; echo 'RESET ROLE; COMMIT;'; } | run -v email="${address:-}" ${CORE_APP_CONNECTIONS:+-v app_connections="$CORE_APP_CONNECTIONS"} \
            ${CORE_APP_LOCK_WAIT:+-v app_lock_wait="$CORE_APP_LOCK_WAIT"} ${CORE_APP_TRANSACTION:+-v app_transaction="$CORE_APP_TRANSACTION"}) || {
        echo "failed in $(printf '%s\n' "$said" | sed -n 's/^loading //p' | tail -1); the database is as it was" >&2
        return 1
    }
    printf '%s\n' "$said" | sed -n '/^operator /p'
}

every_file_is_listed
tables_only=
case "${1:?an empty database, --tables, --check or --hash}" in
    --check) exit ;;
    --hash) hash_of; exit ;;
    --tables) tables_only=yes; shift ;;
    *) address=${FIRST_OPERATOR_EMAIL:-}
       [[ ${#address} -le 254 && "$address" =~ $ADDRESS ]] ||
           { echo "FIRST_OPERATOR_EMAIL: the address of the first operator, one address" >&2; exit 2; } ;;
esac
database=${1:?an empty database}
is_empty || { echo "$database already holds a brain: it moves by steps/, or into a new database by carry" >&2; exit 2; }
make_brain
