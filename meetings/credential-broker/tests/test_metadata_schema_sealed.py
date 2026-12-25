"""metadata.sqlite's schema is sealed like every other database schema in the repository.

`shared/checks/tree/schema_digest.py` reads `metadata.py`'s DDL (the tables and the additive columns), builds it
in an in-memory SQLite, and records every column and index in `meetings/shared/checks/seals/schema.json`; `gate:db-schema` fails on any
drift until a deliberate `pnpm seal:schema`. This test holds the seal to what `open_schema` actually
creates, so the digest cannot describe a schema the broker does not build.
"""
import json
import sqlite3
from pathlib import Path

from credential_broker import metadata

REPO = Path(__file__).resolve().parents[3]
KEY = "meetings/credential-broker/src/credential_broker/metadata.py"


def _built() -> dict:
    c = sqlite3.connect(":memory:")
    metadata.open_schema(c)
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    return {t: sorted(r[1] for r in c.execute(f"PRAGMA table_info({t})")) for t in sorted(tables)}


def _built_indexes() -> set:
    c = sqlite3.connect(":memory:")
    metadata.open_schema(c)
    return {" ".join(sql.split()) for (sql,) in c.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL")}


def test_the_seal_holds_every_table_and_column_open_schema_creates():
    seal = json.loads((REPO / "meetings/shared/checks/seals/schema.json").read_text())
    assert KEY in seal, "metadata.sqlite's DDL is not in meetings/shared/checks/seals/schema.json — run `pnpm seal:schema`"
    assert {t: sorted(c for c in cols if not c.startswith("__")) for t, cols in seal[KEY].items()} == _built()


def test_the_seal_holds_each_table_as_open_schema_creates_it():
    seal = json.loads((REPO / "meetings/shared/checks/seals/schema.json").read_text())
    c = sqlite3.connect(":memory:")
    metadata.open_schema(c)
    built = {name: " ".join(sql.split()) for name, sql in c.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    assert {t: cols["__create__"] for t, cols in seal[KEY].items()} == built


def test_the_seal_holds_every_index_open_schema_creates():
    seal = json.loads((REPO / "meetings/shared/checks/seals/schema.json").read_text())
    sealed = {sql for cols in seal[KEY].values() for sql in cols.get("__indexes__", "").split("; ") if sql}
    assert sealed == _built_indexes()
