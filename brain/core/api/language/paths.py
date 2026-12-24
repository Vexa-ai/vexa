"""A value read from a record's body by its dotted path; MISSING when it is not there."""



# ---- reading values: copies, never computed ------------------------------------------------------------------------------
MISSING = object()


def walk(obj, dotted):
    for seg in dotted.split("."):
        if not isinstance(obj, dict) or seg not in obj: return MISSING
        obj = obj[seg]
    return obj
