"""Sign-in admission on a database that already holds case-variant duplicates of one address.

`Anna@acme.test` (the older account, an administrator) and `anna@acme.test` (made later) both
match the folded address. Admission reads the same account every other lookup by address reads,
the oldest row, so the reason it reports does not depend on which row a query plan reaches first.
No database: the session matches rows the way the SQL does and, like a plan with no ORDER BY, may
hand them back newest first.
"""
import asyncio
from types import SimpleNamespace

from vexa_identity.signin import admission


class _Session:
    def __init__(self, rows):
        self._rows = rows

    async def execute(self, stmt):
        values = stmt.compile().params.values()
        wanted = {w for v in values for w in (v if isinstance(v, (list, tuple)) else [v]) if isinstance(w, str)}
        found = [r for r in self._rows if r.email.lower() in wanted]
        found.sort(key=lambda r: r.id, reverse="ORDER BY users.id" not in str(stmt))
        return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: found[0] if found else None))


def test_the_older_admin_row_decides_the_reason(monkeypatch):
    async def no_allow(db):
        return []

    monkeypatch.setattr(admission, "effective_allow", no_allow)
    monkeypatch.delenv("VEXA_ADMIN_EMAILS", raising=False)
    monkeypatch.delenv("VEXA_ADMIN_ACCOUNT", raising=False)
    db = _Session([SimpleNamespace(id=11, email="Anna@acme.test", data={"is_admin": True}),
                   SimpleNamespace(id=12, email="anna@acme.test", data={})])
    for asked in ("anna@acme.test", "Anna@acme.test", " ANNA@acme.test "):
        assert asyncio.run(admission.admit(asked, db)) == (True, admission.WHY_ADMIN)
