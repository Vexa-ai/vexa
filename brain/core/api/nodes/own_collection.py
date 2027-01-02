"""Of a Collection that each Group has for itself: which is my Group's own?"""


def own_of(base, collection, make=False):
    """My Group's own of it; any other Collection is meant itself. None: there is none yet, and it was not to be made."""
    [(own,)] = base.execute("SELECT core_own_collection(%s, make => %s)::text", (collection, make))
    return own
