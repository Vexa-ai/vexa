#!/usr/bin/env python3
"""Canonical JSON digest of the SQLAlchemy DB schema (tables, columns and indexes), from the model SOURCE —
no SQLAlchemy import, no database. stdlib ``ast`` only, so it runs on the CI runner with nothing
installed.

The authoritative schema is admin-api's models (it owns the tables; its ``ensure_schema`` creates
them) plus meeting-api's byte-faithful mirror and each service-private SQLite whose DDL is a source constant (``SQLITE_DDL_FILES``:
the credential broker's ``metadata.sqlite``). ``gate:db-schema`` diffs this digest against
``meetings/shared/checks/seals/schema.json``; ANY table, column, index or constraint add, drop, or change trips the gate and requires a deliberate
``pnpm seal:schema`` re-seal — a human review step. So the DB schema cannot drift silently and a
stray migration/model edit is caught in CI (the "no unreviewed database changes" rule, enforced).

Emits ``{ "<model-file>": { "<table>": { "<column>": "<normalized Column(...) source>" } } }`` with
tables and columns sorted, so only a real structural change moves the bytes (comments/formatting/
column-reordering do not). A table's indexes and constraints sit beside its columns under keys
no column can have: ``__table_args__`` (a model's ``__table_args__``, each entry's source, sorted),
and for SQLite ``__create__`` (the table's ``CREATE TABLE`` text as SQLite keeps it, so its table
constraints are sealed) and ``__indexes__`` (its ``CREATE INDEX`` statements, sorted).

What is sealed of a model is its source text. An index or column whose SQL comes from a name
(``text(not_terminal_sql())``, ``text(SOME_CONSTANT)``) is sealed by that name: a change to the
function or constant it reads is not seen. An ``Index(...)`` declared outside a model class is not
read either.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# The schema-of-record + its mirror. Add a file here only when a NEW service owns real tables.
# Each service's file is the first of its paths that the tree has.
MODEL_FILES = [
    ["meetings/identity/vexa_identity/schema/models.py"],
    ["meetings/meeting-api/vexa_meeting_api/meeting/tables/models.py"],
]
# The tables both services may take from the shared library instead of declaring them.
SHARED_MODELS = "meetings/shared/library/vexa_shared/meeting_tables/models.py"

# SQLite databases a service creates from DDL it carries as source constants, not models: the file,
# the `executescript` constant, and the additive-column constants — `(column, decl)` pairs for the
# first table named in `columns_table`, `(table, column, decl)` triples in the others. The constants
# are read with `ast.literal_eval` (never imported) and built in an in-memory SQLite, so what is
# sealed is what SQLite makes of the DDL: each column's declared type, NOT NULL, default and key.
SQLITE_DDL_FILES = [
    {"path": "meetings/credential-broker/src/credential_broker/metadata.py",
     "script": "_SCHEMA", "columns": "_COLUMNS", "columns_table": "connections",
     "other_columns": "_OTHER_COLUMNS"},
]


def _source(node: ast.AST) -> str:
    """The node's source, the same on every Python: 3.9 writes ``lambda : x``, later ones ``lambda: x``."""
    return ast.unparse(node).replace("lambda :", "lambda:")


def _is_column_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
    return name in ("Column", "mapped_column")


def _tablename(cls: ast.ClassDef):
    for stmt in cls.body:
        targets = (
            stmt.targets if isinstance(stmt, ast.Assign)
            else [stmt.target] if isinstance(stmt, ast.AnnAssign) else []
        )
        for t in targets:
            if isinstance(t, ast.Name) and t.id == "__tablename__":
                if isinstance(stmt.value, ast.Constant):
                    return stmt.value.value
    return None


def _table_args(value: ast.AST) -> str:
    """A model's ``__table_args__``: each entry's source, sorted, so reordering the entries moves nothing."""
    entries = value.elts if isinstance(value, (ast.Tuple, ast.List)) else [value]
    return "; ".join(sorted(_source(e) for e in entries))


def _columns(cls: ast.ClassDef) -> dict:
    cols: dict = {}
    for stmt in cls.body:
        named = (stmt.targets[0] if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                 else stmt.target if isinstance(stmt, ast.AnnAssign) else None)
        if isinstance(named, ast.Name) and named.id == "__table_args__" and stmt.value is not None:
            cols["__table_args__"] = _table_args(stmt.value)
            continue
        target = value = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            target, value = stmt.targets[0].id, stmt.value
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            target, value = stmt.target.id, stmt.value
        if target and _is_column_call(value):
            cols[target] = _source(value)  # normalized column definition (type + flags)
    return cols


def _constants(tree: ast.Module) -> dict:
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return out


def sqlite_digest(spec: dict) -> dict:
    import sqlite3

    consts = _constants(ast.parse((ROOT / spec["path"]).read_text(), filename=spec["path"]))
    c = sqlite3.connect(":memory:")
    c.executescript(consts[spec["script"]])
    for name, decl in consts.get(spec.get("columns", ""), ()):
        c.execute(f"ALTER TABLE {spec['columns_table']} ADD COLUMN {name} {decl}")
    for table, name, decl in consts.get(spec.get("other_columns", ""), ()):
        c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    tables: dict = {}
    names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    for t in sorted(names):
        cols = {}
        for _cid, col, typ, notnull, default, pk in c.execute(f"PRAGMA table_info({t})"):
            cols[col] = " ".join(x for x in (typ, "NOT NULL" if notnull else "",
                                             f"DEFAULT {default}" if default is not None else "",
                                             "PRIMARY KEY" if pk else "") if x)
        indexes = sorted(" ".join(sql.split()) for (sql,) in c.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (t,)))
        if indexes:
            cols["__indexes__"] = "; ".join(indexes)
        (create,) = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
        cols["__create__"] = " ".join(create.split())
        tables[t] = dict(sorted(cols.items()))
    return tables


def _model_tables(tree: ast.Module) -> dict:
    return {_tablename(node): dict(sorted(_columns(node).items()))
            for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and _tablename(node)}


def _shared_tables(tree: ast.Module) -> dict:
    """The tables whose classes this module imports from the shared library."""
    names = {a.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
             and (node.module or "").startswith("vexa_shared.meeting_tables") for a in node.names}
    if not names:
        return {}
    shared = ast.parse((ROOT / SHARED_MODELS).read_text(), filename=SHARED_MODELS)
    return {_tablename(node): dict(sorted(_columns(node).items()))
            for node in ast.walk(shared) if isinstance(node, ast.ClassDef) and node.name in names and _tablename(node)}


def digest() -> dict:
    out: dict = {}
    for spec in SQLITE_DDL_FILES:
        out[spec["path"]] = sqlite_digest(spec)
    for paths in MODEL_FILES:
        rel = next((p for p in paths if (ROOT / p).exists()), paths[0])
        tree = ast.parse((ROOT / rel).read_text(), filename=rel)
        tables = {**_shared_tables(tree), **_model_tables(tree)}
        out[rel] = dict(sorted(tables.items()))
    return out


if __name__ == "__main__":
    print(json.dumps(digest(), indent=2, sort_keys=True))
