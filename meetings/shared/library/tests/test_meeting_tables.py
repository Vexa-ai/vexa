"""The tables as Postgres is told to make them. A change here is a schema step, never a clean-up."""
from pathlib import Path

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from vexa_shared.meeting_tables import Base


def ddl() -> str:
    dialect = postgresql.dialect()
    statements = []
    for table in Base.metadata.sorted_tables:
        statements.append(str(CreateTable(table).compile(dialect=dialect)).strip())
        statements += sorted(str(CreateIndex(index).compile(dialect=dialect)) for index in table.indexes)
    return "\n".join(line.rstrip() for line in ";\n".join(statements).splitlines()) + ";\n"


def test_the_tables_are_the_ones_every_database_has():
    assert ddl() == (Path(__file__).parent / "meeting_tables.sql").read_text()
