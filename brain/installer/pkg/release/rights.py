"""Who gets which right on a record of a release: holder, right, object. Who is in a group is not in it, though that gives rights too:
what an install says before it writes comes from the brain's answer, not from here."""
from typing import NamedTuple

EVERYONE = "00000000-0000-0000-0000-000000000001"


class Grant(NamedTuple):
    holder: str    # everyone, a group or an automation's identity, by key
    right: str     # see or change
    target: str    # a record or a collection, by key


def grants_of(records) -> list[Grant]:
    """All of them in one list, sorted, so two releases can be compared line by line."""
    return sorted(Grant("everyone" if grant.get("holder") == EVERYONE else grant.get("holder") or grant["holder_key"], grant["kind"], record["key"])
                  for record in records for grant in record.get("grants", ()))
