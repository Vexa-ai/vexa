# MIGRATION-0013: keys and sessions are found by a hash (`api_tokens.token_hash`)

**Status:** part 1 is in the SSOT model and `ensure_schema` applies it on a live database. Part 2
erases the stored values. It is an **operator command that no start, deploy or migration Job runs, and
it has no way back**.

## Part 1: add, fill, look up by hash

| Step | Runs | Lock |
|---|---|---|
| `ADD COLUMN token_hash VARCHAR(64)`, nullable, no default | in the convergence transaction | a catalog change, under its bounded lock |
| fill: `encode(sha256(convert_to(token, 'UTF8')), 'hex')` for rows with no hash | after the commit, 1000 rows per transaction, rows in use skipped | row locks only |
| `CREATE UNIQUE INDEX CONCURRENTLY ux_api_tokens_token_hash` | after the fill | blocks no read or write |

- The fill and the index build touch every row, so neither runs under the convergence's lock on
  `api_tokens`: every `/internal/validate` would wait for it (MIGRATION-0007, 0008).
- Unique indexes are normally built inside the transaction and stop the start when they fail. This one
  is marked `info={"concurrently": True}`: until part 2 the unique index on `token` already keeps the
  hashes unique, so a missing one costs speed only. Part 2 refuses to run without it.
- The fill selects only rows with no hash. Running it twice, or in several replicas at once, is safe.
- The values are hashed inside Postgres and are not read out. The hash is plain SHA-256
  (`people/key_hash.py` says why that is enough).

### What the migration step does when a part is held up

`python -m admin_api.migrate` runs once per deploy, before the services are replaced. When a row is left without
its hash or the index is missing or INVALID, it tries that part again every 10 s for about three minutes
(`key_hashes.py`). Between two tries it holds no lock and has no open transaction.

| What holds it up | Let go within the time | Not let go |
|---|---|---|
| an older transaction, such as a dump | the index is made | the index stays missing or INVALID |
| a row in use | the row gets its hash | the row is counted |
| an index of that name made by hand without UNIQUE (`valid but not unique`) | never: no try changes it | the step logs once the statements that replace it, to be run one at a time, and ends as soon as no row is left without a hash |

Its last line is one of these, and it exits 0 with either:

```
[admin-schema] key hashes COMPLETE: 0 row(s) without a hash; index ux_api_tokens_token_hash is valid and unique
[admin-schema] key hashes INCOMPLETE: 1 row(s) without a hash; index ux_api_tokens_token_hash is INVALID
```

INCOMPLETE stops nothing: every key is still found. A row without a hash gets it when its key is next used. Without
the index each lookup reads the whole table, which a large `api_tokens` feels. The next convergence by the
table's owner finishes both: a start of admin-api where it owns the tables, else the next run of this step.

A start of admin-api tries once and does not wait.

### A row with no hash

While both releases run, the previous one still inserts rows without a hash, possibly after the
last fill. `validation/api_keys.py::find_key` therefore looks a key up by hash and, only when that finds nothing, by
value. It then stores the hash, so a row takes that path once. Without this, a key made during a rolling
start would be refused until the next start. An unknown key costs two indexed reads. Once part 2 has
run, no value is left for the second read to find.

### What part 1 writes in `token` for a new key: the value

| Choice | Way back | Cost |
|---|---|---|
| **the value (chosen)** | the previous release finds every key, those made after the upgrade included | new values stay readable in the database until part 2 |
| a placeholder | keys and sign-ins made after the upgrade stop working on the previous release, and are refused by its replicas during the rolling start itself | none stored |

A placeholder would break the way back, and break new sign-ins during every rolling start. So **part 1
alone does not protect a stolen database or backup; part 2 does.** Run part 2 once the release has
proven itself.

### Rollback of part 1

Deploy the previous image. It ignores `token_hash` and works on every key. Nothing has to be undone;
the next upgrade fills what it wrote meanwhile.

## Part 2: erase the values

Before:

- every replica runs this release, and nobody intends to return to the previous one;
- every other service of yours that reads `api_tokens` directly finds a key by its hash, on every replica. One that
  finds it by `token` refuses every key after the erase, and so does its previous version if you put it back;
- nothing reads a key's value back from the table: after the erase there is none to read.

```bash
python -m admin_api.erase_key_values           # counts only, writes nothing
python -m admin_api.erase_key_values --apply   # erases, no way back
```

Run it inside an admin-api container; it reads the service's own database settings. `--apply`:

1. refuses unless `ux_api_tokens_token_hash` exists, is valid and is unique;
2. in one short transaction makes `token` nullable and adds the trigger `api_tokens_keep_hash_only`,
   which stores the hash and drops the value of every row inserted from then on, by any release;
3. sets `token` to NULL in batches, writing the hash in the same statement;
4. counts again and exits 1 if a value is left. Running it again continues.

**There is no way back.** A value cannot be computed from its hash. On the previous release every key
and session, old and new, is then refused, and nothing restores them but a database backup. NULL is used
rather than a marker because the previous release would accept any marker as a key.

Erased values can remain in dead rows until Postgres reuses the space, and in write-ahead logs and
backups until those expire. `VACUUM FULL api_tokens` rewrites the table at once, holding every lookup
while it runs, so it belongs in a maintenance window.

| Rule | How | Enforced by |
|---|---|---|
| every lookup goes by hash | `validation/api_keys.py::find_key`, the one lookup | `tests/test_token_hash.py` |
| the previous release keeps working after part 1 | the value stays in `token` | `tests/test_token_hash_pg.py` |
| the erase is an operator's act | no other module imports it | `tests/test_token_hash.py::test_nothing_but_an_operator_runs_the_erase` |
| values and hashes are never logged | counts and error types only; `hide_parameters` on the engine | `tests/test_token_hash.py`, `tests/test_token_hash_pg.py` |
| no unreviewed DB change | `meetings/shared/checks/seals/schema.json` re-sealed | `gate:db-schema` |
