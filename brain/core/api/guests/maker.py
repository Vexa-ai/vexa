"""What the maker of a Site is told: how much goes out with each thing they put in, what a guest will not find, and who opened it."""

from core.api.guests.who import not_there
from core.api.nodes import asked
from core.api.nodes.form import read_lines
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

MOST_ASKED = MOST_OPENED = 100          # Nodes in one question, and guests in one answer. Of more guests the answer says that it is cut


def brings(caller, site, ids=None):
    """* {"brings": {what was put in: {"out", "inside"}}, "missing": {an id: None, or what keeps it inside}}. ids: those that the pages of the Site show.
    And for its maker alone {"opened": [{"at", "who"?}], "opened_cut"?}: when each guest was there last, the newest first."""
    site, ids = asked.id_of(site, "site"), asked.ids_of(ids) if ids else []
    if len(ids) > MOST_ASKED: raise Refusal(413, "too_big", "At most %d Nodes at once." % MOST_ASKED, most=MOST_ASKED)
    with as_caller(caller) as base:
        seen = read_lines(base, [site], {}).get(site)
        if seen is None: raise not_there()
        base.execute("SELECT core_must('write', %s)", (site,))
        put_in = base.execute("SELECT id, goes, stays FROM core_site_brings(%s)", (site,))
        lacks = base.execute("SELECT id, kept, by FROM core_site_lacks(%s, %s::uuid[])", (site, ids)) if ids else []
        came = base.execute("SELECT who, at FROM core_site_opened(%s, %s)", (site, MOST_OPENED + 1)) if seen.owner == caller.account else None
    return {"brings": {row.id: {"out": row.goes, "inside": row.stays} for row in put_in},
            "missing": {row.id: (row.by or "") if row.kept else None for row in lacks},
            **({} if came is None else {"opened": [_opened(row) for row in came[:MOST_OPENED]]}), **({"opened_cut": True} if len(came or ()) > MOST_OPENED else {})}


def _opened(row):
    """Without `who` it was somebody the maker does not see."""
    return {"at": row.at.isoformat(), **({"who": row.who} if row.who else {})}
