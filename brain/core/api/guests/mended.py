"""A text as a guest reads it. What is not in the Site stands there by the name it is given in the text, with no link and no id; what it is called is told to nobody.

`inside`: {id: name} of all that is named and is in the Site."""

import re

from core.api.language.check_value import ID

NAMED = re.compile(r"\[\[(?:([^\[\]|]*)\|)?(%s)\]\]|(%s)" % (ID.pattern, ID.pattern), re.I)       # [[Ada|<id>]], [[<id>]], and an id by itself
GONE = object()


def is_id(said) -> bool: return isinstance(said, str) and ID.fullmatch(said.lower()) is not None


def ids_in(said) -> set:
    """* Every id that stands anywhere in it."""
    if isinstance(said, str): return set(ID.findall(said.lower()))
    if isinstance(said, dict): return set().union(*map(ids_in, said), *map(ids_in, said.values()))
    return set().union(*map(ids_in, said)) if isinstance(said, list) else set()


def names_another(said, inside) -> bool:
    """* Is there a value in it that is the id of something which is not in the Site: then it tells about that one."""
    if isinstance(said, str): return is_id(said) and said.lower() not in inside
    if isinstance(said, dict): return any(names_another(one, inside) for one in (*said, *said.values()))
    return isinstance(said, list) and any(names_another(one, inside) for one in said)


def mended(said, inside):
    """* The same with its texts mended. A value that is only the id of what is not in the Site goes, with its field."""
    given = _mended(said, inside)
    return None if given is GONE else given


def _mended(said, inside):
    if isinstance(said, str): return GONE if names_another(said, inside) else NAMED.sub(lambda found: _word(found, inside), said)
    if isinstance(said, list): return [one for one in (_mended(one, inside) for one in said) if one is not GONE]
    if not isinstance(said, dict): return said
    parts = ((_mended(name, inside), _mended(one, inside)) for name, one in said.items())
    return {name: one for name, one in parts if name is not GONE and one is not GONE}


def _word(found, inside):
    name, id = found[1], (found[2] or found[3]).lower()
    if id not in inside: return name or ""
    return "[[%s|%s]]" % (inside[id], id) if found[2] and name is None else found[0]
