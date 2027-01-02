"""How far did a reader get? One line of the database each, so that after a restart it goes on from its own place.

  changes    the Worker in the news; and once more for each Group that is behind, for it had too many runs waiting
  schedule   a clock that goes through many Nodes: where its last share ended. The slot itself the database keeps, with the run
  outside    an Automation at a service, for each Mapping and Node it reads for
"""

import json

from core.api.request.forms import THE_WORKER
from core.api.request.transaction import as_caller


def place_of(reader, what, source=None, node=None):
    """None: it never began."""
    with as_caller(THE_WORKER) as base: rows = base.execute("SELECT value FROM core_place_of(%s, %s, %s, %s)", (reader, what, source, node))
    return rows[0].value if rows else None


def save_place(reader, what, source, node, value, first=None):
    """first(base): what is asked before, in the same write. value None: the place is forgotten."""
    with as_caller(THE_WORKER) as base:
        if first: first(base)
        base.execute("SELECT core_save_place(%s, %s, %s, %s, %s::jsonb)", (reader, what, source, node, None if value is None else json.dumps(value)))


def newest_change(base):
    """The number of the newest change there is."""
    return base.execute("SELECT number FROM core_changes(NULL, NULL, 1)")[-1].number


def places_behind(base):
    """{on whose account: the number of the change up to which what begins on it was queued}. Usually nobody."""
    return {str(row.share): row.pos for row in base.execute("SELECT share, pos FROM core_places_behind()")}
