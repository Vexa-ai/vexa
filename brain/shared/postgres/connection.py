"""How does Python speak to PostgreSQL? Over libpq, the library of PostgreSQL itself, which stands wherever psql does.

    with connect("host=… dbname=brain") as base:
        base.execute("SELECT id, rev FROM node WHERE id = %s", (id,)).fetchall()       each row is read by place or by name

An address is all that libpq takes: a line of words, a postgresql:// address, or nothing and the PG… of the environment. So are TLS and passwords.
No other file knows how libpq is called: a wrong call does not raise an error here, it ends the process."""

import contextlib
import ctypes
import functools
import itertools
import re
import sys
import threading
from collections import namedtuple
from types import SimpleNamespace

from shared.postgres import values

PLAN_IS_OLD = "0A000", "XX000"  # what it reads was changed since
KEPT = 100                      # questions a connection keeps planned; the server holds a plan for each
A_ROW_OR_NONE, IDLE, REFUSED = (1, 2), 0, 3         # PGRES_COMMAND_OK and _TUPLES_OK; PQTRANS_IDLE and _INERROR

AT, TEXT, NUMBER = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
MANY = ctypes.POINTER(TEXT)
SAID = ctypes.CFUNCTYPE(None, AT, TEXT)
NOBODY_HEARS = SAID(lambda _, text: None)       # a notice of the server has what people wrote in it, and libpq would print it


class Option(ctypes.Structure):
    _fields_ = [("name", TEXT), ("variable", TEXT), ("usual", TEXT), ("value", TEXT), ("label", TEXT), ("shown", TEXT), ("size", NUMBER)]


# {function: (what it gives, what it takes)}. Those that wait let the other threads go on. The others do not: a thread that lets go at each value of
# an answer waits for its turn a thousand times.
WAIT = {"PQconnectdbParams": (AT, MANY, MANY, NUMBER), "PQfinish": (None, AT), "PQexec": (AT, AT, TEXT),
        "PQexecParams": (AT, AT, TEXT, NUMBER, AT, MANY, AT, AT, NUMBER), "PQprepare": (AT, AT, TEXT, TEXT, NUMBER, AT),
        "PQexecPrepared": (AT, AT, TEXT, NUMBER, MANY, AT, AT, NUMBER), "PQclosePrepared": (AT, AT, TEXT), "PQcancelBlocking": (NUMBER, AT),
        "PQencryptPasswordConn": (AT, AT, TEXT, TEXT, TEXT)}
AT_ONCE = {"PQstatus": (NUMBER, AT), "PQtransactionStatus": (NUMBER, AT), "PQerrorMessage": (TEXT, AT), "PQdb": (TEXT, AT),
           "PQsetNoticeProcessor": (AT, AT, SAID, AT), "PQcancelCreate": (AT, AT), "PQcancelFinish": (None, AT), "PQfreemem": (None, AT),
           "PQresultStatus": (NUMBER, AT), "PQresultErrorField": (TEXT, AT, NUMBER), "PQresultErrorMessage": (TEXT, AT), "PQclear": (None, AT),
           "PQntuples": (NUMBER, AT), "PQnfields": (NUMBER, AT), "PQfname": (TEXT, AT, NUMBER), "PQftype": (ctypes.c_uint, AT, NUMBER),
           "PQgetvalue": (TEXT,), "PQgetisnull": (NUMBER, AT, NUMBER, NUMBER), "PQcmdTuples": (TEXT, AT),
           "PQconninfoParse": (ctypes.POINTER(Option), TEXT, ctypes.POINTER(AT)), "PQconninfoFree": (None, AT)}


class Error(Exception):
    """The database refused, or was not reached. `sqlstate`: its code, None when it is a fault of whoever asked. `says`, `detail`, `constraint` and `function` as the
    server names them: `function` is exec_stmt_raise when one of our own functions said it."""

    def __init__(self, text, sqlstate=None, says=None, detail=None, constraint=None, function=None):
        super().__init__(text)
        self.sqlstate, self.says, self.detail, self.constraint, self.function = sqlstate, says or text, detail, constraint, function


class NoConnection(Error):
    """It was not reached, or it broke. What was being written may be in or not."""

    def __init__(self, text): super().__init__(text, "08006")


@functools.cache
def libpq():
    """At the first connection: what never asks a database needs no libpq."""
    name = "libpq.5.dylib" if sys.platform == "darwin" else "libpq.so.5"
    try: waits, at_once = ctypes.CDLL(name), ctypes.PyDLL(name)
    except OSError as why: raise Error("libpq is not here, the package postgresql-client brings it: %s" % why) from None
    made = SimpleNamespace()
    for library, functions in ((waits, WAIT), (at_once, AT_ONCE)):
        for function, (gives, *takes) in functions.items():
            try: one = library[function]
            except AttributeError: raise Error("libpq is older than 17") from None
            one.restype, one.argtypes = gives, takes or None        # PQgetvalue says none: looking at them doubles the time of a long answer
            made.__dict__[function] = one
    return made


def connect(address="", keeps=False, **more):
    """`more` in the words of libpq, such as connect_timeout, comes before what the address says. keeps: a question is planned once, for whoever asks the
    same again and again."""
    said = {"client_encoding": "UTF8", **more}
    words = ([b"dbname"] if address else []) + [word.encode() for word in said]
    texts = ([address.encode()] if address else []) + [str(text).encode() for text in said.values()]
    form = TEXT * (len(words) + 1)
    at = libpq().PQconnectdbParams(form(*words, None), form(*texts, None), 1)
    if libpq().PQstatus(at):
        why = libpq().PQerrorMessage(at).decode(errors="replace").strip()
        libpq().PQfinish(at)
        raise NoConnection(why)
    libpq().PQsetNoticeProcessor(at, NOBODY_HEARS, None)
    return Connection(at, keeps)


class Connection:
    """Each question is a write of its own where no transaction was opened. One question at a time: a second thread waits."""

    def __init__(self, at, keeps): self._at, self._keeps, self._kept, self._names, self._one = at, keeps, {}, itertools.count(), threading.Lock()

    def __enter__(self): return self
    def __exit__(self, *_): self.close()
    def __del__(self): self.close()             # one that was forgotten would keep its place at the server

    def execute(self, sql, given=None):
        """`%s` stands for a value, or `%(name)s` for one of a dict, and where values are given, even none, %% for a %."""
        if given is not None: sql, names = _numbered(sql)
        if isinstance(given, dict): given = [given[name] for name in names]
        try: types, texts = values.sent(given or ())
        except ValueError as why: raise Error(str(why), "22021") from None          # as the server says it of a sign it cannot keep
        asks = sql.encode()
        with self._one:
            try: return self._answer(self._ask(asks, types, (TEXT * len(texts))(*texts)))
            except Error as no:
                if no.sqlstate in PLAN_IS_OLD: self._forget((asks, types))
                raise

    @contextlib.contextmanager
    def transaction(self):
        """All of it is kept, or nothing."""
        if not self.idle(): raise NoConnection("it broke before") if libpq().PQstatus(self._at) else Error("one transaction inside another")
        self._say(b"BEGIN")
        try: yield self
        except BaseException:
            with contextlib.suppress(NoConnection): self._say(b"ROLLBACK")
            raise
        self._say(b"ROLLBACK" if libpq().PQtransactionStatus(self._at) == REFUSED else b"COMMIT")

    def idle(self): return libpq().PQtransactionStatus(self._at) == IDLE

    def cancel(self):
        """Said by another thread: what runs here ends. It takes as long as connect_timeout at the most. Nobody may close the connection meanwhile."""
        asks = libpq().PQcancelCreate(self._at)
        try: libpq().PQcancelBlocking(asks)
        finally: libpq().PQcancelFinish(asks)

    def close(self):
        with self._one:
            libpq().PQfinish(self._at)
            self._at = None                 # libpq knows nothing as a connection that broke

    @property
    def closed(self): return self._at is None

    @property
    def database(self): return libpq().PQdb(self._at).decode()

    def hashed(self, user, password):
        """What the server keeps instead of the password."""
        made = libpq().PQencryptPasswordConn(self._at, password.encode(), user.encode(), b"scram-sha-256")
        if not made: raise Error(libpq().PQerrorMessage(self._at).decode(errors="replace").strip())
        try: return ctypes.string_at(made).decode()
        finally: libpq().PQfreemem(made)

    def _say(self, word):
        with self._one: self._answer(libpq().PQexec(self._at, word))

    def _ask(self, sql, types, texts):
        many, kinds = len(texts), (ctypes.c_uint * len(types))(*types)
        if not self._keeps:
            return libpq().PQexecParams(self._at, sql, many, kinds, texts, None, None, 0) if many else libpq().PQexec(self._at, sql)
        name = self._kept.pop((sql, types), None)
        if name is None:
            if len(self._kept) >= KEPT: self._forget(next(iter(self._kept)))
            name = b"kept_%d" % next(self._names)
            self._answer(libpq().PQprepare(self._at, name, sql, many, kinds))
        self._kept[sql, types] = name           # what was asked last goes last
        return libpq().PQexecPrepared(self._at, name, many, texts, None, None, 0)

    def _forget(self, asked):
        if asked in self._kept: libpq().PQclear(libpq().PQclosePrepared(self._at, self._kept.pop(asked)))

    def _answer(self, result):
        try:
            if libpq().PQresultStatus(result) not in A_ROW_OR_NONE: raise self._error(result)
            return Answer(result)
        finally: libpq().PQclear(result)

    def _error(self, result):
        code, says, detail, constraint, function = (text and text.decode(errors="replace") for text in (libpq().PQresultErrorField(result, ord(one)) for one in "CMDnR"))
        text = (libpq().PQresultErrorMessage(result) or libpq().PQerrorMessage(self._at)).decode(errors="replace").strip()
        if code is None and libpq().PQstatus(self._at): return NoConnection(text)
        return Error(text, code, says, detail, constraint, function)


class Answer:
    """`description`: the names of the columns, None when the question gives no rows. `rowcount`: how many rows it gave or changed."""

    def __init__(self, result):
        columns, rows = range(libpq().PQnfields(result)), range(libpq().PQntuples(result))
        self.description = [libpq().PQfname(result, column).decode() for column in columns] or None
        self.rowcount = int(libpq().PQcmdTuples(result) or 0)
        self._rows = map(_row(tuple(self.description)), zip(*[self._column(result, column, rows) for column in columns])) if columns else iter(())

    @staticmethod
    def _column(result, column, rows):
        """All its values. No text of PostgreSQL has a zero in it, so each is read up to its end; nothing at all is an empty text or NULL."""
        value, read = libpq().PQgetvalue, values.reader(libpq().PQftype(result, column))
        at = AT(result)
        found = [value(at, row, column) for row in rows]
        if b"" not in found: return [read(raw) for raw in found]
        return [None if raw == b"" and libpq().PQgetisnull(result, row, column) else read(raw) for row, raw in enumerate(found)]

    def __iter__(self): return self._rows
    def fetchall(self): return list(self._rows)
    def fetchone(self): return next(self._rows, None)


@functools.lru_cache(1000)
def _row(names): return namedtuple("Row", names, rename=True)._make


@functools.lru_cache(1000)
def _numbered(sql):
    """libpq counts the values: $1, $2. -> (the question, the name of each value)"""
    names: dict = {}
    def number(found): return "%" if found[0] == "%%" else "$%d" % names.setdefault(found[1] or len(names), len(names) + 1)
    return re.sub(r"%(?:%|s|\((\w+)\)s)", number, sql), tuple(names)


# ---- An address, and a name in a question

def parts_of(address):
    """{word: text}, of any form of address."""
    why = AT()
    found = libpq().PQconninfoParse(address.encode(), ctypes.byref(why))
    if not found:
        libpq().PQfreemem(why)
        raise Error("this is no address of a database")                 # what libpq says of it may have the password in it
    try: return {one.name.decode(): one.value.decode() for one in itertools.takewhile(lambda one: one.name, found) if one.value is not None}
    finally: libpq().PQconninfoFree(found)


def address_of(parts): return " ".join("%s='%s'" % (word, str(text).replace("\\", r"\\").replace("'", r"\'")) for word, text in parts.items())


def name(text): return '"%s"' % text.replace('"', '""')


def literal(text): return "'%s'" % text.replace("'", "''")
