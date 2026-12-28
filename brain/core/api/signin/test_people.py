"""Whether a person is a test person: who made it, and whether it is the owner's end-to-end person. The doors that make and end test
people stand in api/test_doors; what a live module asks of them is answered here."""

import re

from core.api.request import transaction
from core.api.signin import admit

SOURCE = "signin"               # the facts test people's doors write
E2E_MARK = "test-account-e2e"   # the fact that marks the owner's end-to-end person
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
MARKED = "SELECT 1 FROM fact WHERE node = %s::uuid AND source = %s AND by = %s::uuid AND body->>'kind' = %s LIMIT 1"


def test_id(operator, owner, n):
    """a test person's id: uuid5 of "test:<owner>:<n>" in the open namespace. The provider's subjects are digits, so no account of it maps
    to such an id, and the id recomputes from the owner: nobody enters a person that was not made from their own id"""
    return admit.open_id(operator, "test:%s:%s" % (owner, n))


def e2e_owner(env):
    """BRAIN_TEST_E2E_PERSON -> the owner's Person id, or None (off). Anything but a lowercase uuid refuses the start."""
    v = (env("BRAIN_TEST_E2E_PERSON") or "").strip()
    if not v: return None
    if not UUID.fullmatch(v): raise SystemExit("refused: BRAIN_TEST_E2E_PERSON is the owner's Person id, a lowercase uuid")
    return v


def e2e_marked(owner, tp):
    """tp carries the end-to-end mark its owner wrote: only the owner's own browser acts as it. Read as the owner, who sees what it
    wrote; a read that fails answers True (refuse when unsure)"""
    try:
        with transaction.tx(owner) as c: return c.execute(MARKED, (tp, SOURCE, owner, E2E_MARK)).fetchone() is not None
    except Exception:
        return True
