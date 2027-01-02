"""How does a value of Python go to PostgreSQL, and how does it come back?   As a text, and beside it the number of its type.

    None                NULL                          a time with a zone     timestamptz
    str                 whatever is wanted there      dict                   jsonb
    int, float, bool    the smallest that holds it    list                   an array of what is in it

A uuid comes back as a text, json as what it holds. A list that shall be jsonb is written `%s::jsonb` and given as a text of JSON."""

import json
import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

# the numbers PostgreSQL has for its types, the same in every database: pg_type.dat. A type, and an array of it
BOOL, BYTES, INT8, INT2, INT4, FLOAT8, DATE, TIMESTAMP, TIMESTAMPTZ, NUMERIC, UUIDS, JSONB = 16, 17, 20, 21, 23, 701, 1082, 1114, 1184, 1700, 2950, 3802
ARRAY = {BOOL: 1000, BYTES: 1001, INT8: 1016, INT2: 1005, INT4: 1007, FLOAT8: 1022, DATE: 1182, TIMESTAMP: 1115, TIMESTAMPTZ: 1185, NUMERIC: 1231,
         UUIDS: 2951, JSONB: 3807}
WHOLE = ((1 << 15, INT2), (1 << 31, INT4), (1 << 63, INT8))


def sent(given):
    """-> (the number of each type, each text or None). ValueError: no text of PostgreSQL can hold this one"""
    types, texts = [], []
    for value in given:
        type, text = _out(value)
        types.append(type)
        texts.append(None if text is None else _bytes(text))
    return tuple(types), texts


def _bytes(text):
    """libpq reads a text up to its first zero, so the rest would be lost without a word."""
    try: raw = text.encode()
    except UnicodeEncodeError: raise ValueError("half a sign in a text") from None
    if b"\0" in raw: raise ValueError("a zero in a text")
    return raw


def _out(value):
    match value:
        case None: return 0, None
        case str(): return 0, value
        case bool(): return BOOL, "t" if value else "f"
        case int(): return next((type for most, type in WHOLE if -most <= value < most), NUMERIC), str(value)
        case float(): return FLOAT8, repr(value)
        case dict(): return JSONB, json.dumps(value)
        case list(): return _array(value)
        case datetime(): return TIMESTAMPTZ if value.tzinfo else TIMESTAMP, value.isoformat()
        case date(): return DATE, value.isoformat()
        case UUID(): return UUIDS, str(value)
        case Decimal(): return NUMERIC, str(value)
        case bytes(): return BYTES, r"\x" + value.hex()
    raise TypeError("nobody said how a %s goes to the database" % type(value).__name__)


def _array(value):
    """Its type is that of what is in it, of whole numbers the largest. Of texts, and of an empty one, it is what is wanted there."""
    types = set()

    def text(one):
        if isinstance(one, list): return "{%s}" % ",".join(map(text, one))
        type, said = _out(one)
        if said is None: return "NULL"
        types.add(type)
        return '"%s"' % said.replace("\\", r"\\").replace('"', r"\"")
    said = text(value)
    if len(types) > 1 and not types <= {INT2, INT4, INT8, NUMERIC}: raise TypeError("a list of several types")
    largest = max(types, key=lambda one: (one == NUMERIC, one == INT8, one == INT4), default=0)
    return ARRAY.get(largest, 0), said


# ---- What comes

def _json(raw): return json.loads(raw.decode())
def _time(raw): return datetime.fromisoformat(raw.decode())


PART = re.compile(rb'"((?:[^"\\]|\\.)*)"|([^{},"]+)|([{}])', re.DOTALL)


def _list_of(read):
    def list_(raw):
        if b'"' not in raw and raw.rfind(b"{") == 0:            # most are so, and it is three times as quick
            return [None if one == b"NULL" else read(one) for one in raw[1:-1].split(b",")] if raw != b"{}" else []
        open = [[]]
        for quoted, plain, brace in PART.findall(raw[raw.index(b"{"):]):       # one that does not begin at 1 says so before it
            if brace == b"{": open.append([])
            elif brace: open[-2].append(open.pop())
            elif plain: open[-1].append(None if plain == b"NULL" else read(plain))
            else: open[-1].append(read(re.sub(rb"\\(.)", rb"\1", quoted, flags=re.DOTALL)))
        return open[0][0]
    return list_


READ = {BOOL: lambda raw: raw == b"t", BYTES: lambda raw: bytes.fromhex(raw[2:].decode()), INT8: int, INT2: int, INT4: int, 26: int, 700: float, FLOAT8: float,
        NUMERIC: lambda raw: Decimal(raw.decode()), DATE: lambda raw: date.fromisoformat(raw.decode()), TIMESTAMP: _time, TIMESTAMPTZ: _time, 114: _json, JSONB: _json}
READ |= {array: _list_of(READ.get(one, bytes.decode)) for one, array in ARRAY.items()}
READ |= {199: _list_of(_json), 1021: _list_of(float), 1028: _list_of(int), **{array: _list_of(bytes.decode) for array in (1002, 1003, 1009, 1015)}}


def reader(type): return READ.get(type, bytes.decode)
