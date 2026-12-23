- **The bundled PostgreSQL is 17.12: check your own indexes after the upgrade.** It moves from 17.11 on Compose,
  Helm and Lite, with no dump and restore. PostgreSQL asks for a `REINDEX` of B-tree indexes on `bpchar` columns without
  a length and of `gist_trgm_ops` indexes; Vexa's schema has neither, indexes you added may. The read-only check is
  in [One-time steps after upgrading](/deployment#postgresql-17-12).
