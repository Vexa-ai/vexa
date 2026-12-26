# fixtures — data the admin-api tests load

- `schema-0.10.sql` — the tables release 0.10.7 creates in an empty database; read by
  `test_upgrade_from_0_10_pg.py`.

_Governed by `shared/docs/docs/governance/architecture.mdx`. This folder owns one concern; its public surface is its `index`/contract; it may depend only on what the dependency-rules allow._
