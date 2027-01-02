"""How a field of a request is read. A wrong one is refused with its name and what was expected: that of a question before the database is asked,
that of an operation in its turn, inside the write, of which then nothing stays."""

import datetime
import json
import re
import uuid

from core.api.request.refusal import Refusal

NAME = re.compile(r"[^\x00-\x1f]{1,200}")


def refuse(what):
    """The refusal for a field that is wrong."""
    return Refusal(400, "invalid", what)


def id_of(value, name="id"):
    """An id in the one form the database writes it."""
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise refuse("%s is not an id" % name) from None


def ids_of(values, name="ids"):
    """A list of ids, each once, in the order they were given."""
    if not isinstance(values, list) or not values:
        raise refuse("%s is a list of ids, and it is not empty" % name)
    return list(dict.fromkeys(id_of(value, name) for value in values))


def words_of(values, name, most=20, least=1):
    """A list of names, such as fields or Kinds. None when none was given."""
    if values is None:
        return None
    if not isinstance(values, list) or not least <= len(values) <= most or not all(isinstance(value, str) and NAME.fullmatch(value) for value in values):
        raise refuse("%s is a list of %d to %d names" % (name, least, most))
    return values


def fields_of(values):
    """The fields of a body that are asked for. None: all of them. An empty list: none of them, only the head of each Node."""
    return words_of(values, "fields", 100, least=0)


def body_wanted(fields):
    """The same as core_read_nodes takes it."""
    return True if fields is None else {"fields": fields}


def whole(value, name, least, most, usual=None):
    """A whole number between two others."""
    if value is None:
        return usual
    if isinstance(value, bool) or not isinstance(value, int) or not least <= value <= most:
        raise refuse("%s is a whole number from %d to %d" % (name, least, most))
    return value


def yes_or_no(value, name):
    """Left out it is a no. The text "false" would be a yes in Python, so it is refused."""
    if value is not None and not isinstance(value, bool):
        raise refuse("%s is true or false" % name)
    return bool(value)


def text(value, name, most=200):
    """A text that is not empty."""
    if not isinstance(value, str) or not value.strip() or len(value) > most:
        raise refuse("%s is a text of 1 to %d characters" % (name, most))
    return value


def time_of(value, name="until"):
    """A time with its zone, or None."""
    if value is None:
        return None
    try:
        if datetime.datetime.fromisoformat(value).tzinfo is not None:
            return value
    except (TypeError, ValueError):
        pass        # refused in the next line, as a time without a zone is
    raise refuse("%s is a time with its zone, such as 2030-01-31T09:00:00Z" % name)


def way_of(value):
    """Along a link, or against it."""
    if value not in ("out", "in"):
        raise refuse("way is out or in")
    return value


def list_of(values, most, name):
    if not isinstance(values, list) or not 1 <= len(values) <= most:
        raise refuse("%s is a list of 1 to %d" % (name, most))
    return values


def only(given, known, what):
    """The object itself, when it has no field but these. A misspelt `untill` would otherwise give a Right that never ends."""
    if not isinstance(given, dict):
        raise refuse("%s is an object" % what)
    extra = sorted(str(name) for name in given if name not in known)
    if extra:
        raise refuse("%s has %s, not %s" % (what, ", ".join(known), ", ".join(extra[:5])))
    return given


def as_json(value):
    """The JSON of a value for the database, or None for None."""
    return None if value is None else json.dumps(value)
