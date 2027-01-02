"""All that somebody and their programs gave to others. Who may see one Node is told with the Node itself: read.py."""

from core.api.nodes import asked, link_kinds, settings
from core.api.nodes.form import decrypt_place, encrypt_place, named
from core.api.request.transaction import as_caller


def rights_given(caller, after=None, most=100):
    """* All that I and my programs gave to others and that has not ended, so that I can take it back."""
    question, most = ["rights_given"], settings.lines_of(most, 100)
    link_kinds.names(fresh=True)                 # asked for now: inside the reading no second one may be opened
    with as_caller(caller) as base:
        # the last line has no Group: it says where the next page begins
        *lines, end = base.execute("SELECT holder, address, node, kind, state, until, by, program, at, place FROM core_rights_given(%s::jsonb, %s)",
                                   (asked.as_json(decrypt_place(caller, question, after)), most))
        rights = [named({"holder": holder, "address": address, "node": node, "kind": kind, "state": state,
                         "until": until and until.isoformat(), "by": by, "program": program, "at": at.isoformat(), "readable": True})
                  for holder, address, node, kind, state, until, by, program, at, _ in lines]
        following = encrypt_place(caller, question, end.place)
        return {"rights": rights, **({"next": following} if following else {})}
