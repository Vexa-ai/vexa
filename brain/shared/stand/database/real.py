"""A real database, new and empty but for the people and the two Nodes of the examples. For the tests of core/sql, on a Linux machine with Docker.

Where the server is, PGHOST, PGPORT, PGUSER and PGPASSWORD say, as to every program of PostgreSQL. The user is a superuser: it makes databases, and becomes
the user of the API without a password."""

import contextlib
import json
import os
import re
import subprocess
import threading
from pathlib import Path

from shared import postgres
from shared.stand import nodes, people

CREATE = Path(__file__).resolve().parents[3] / "core/sql/create/create"
API_MAY_CALL = CREATE.with_name("api-may-call.sql")
A_RIGHT = re.compile(r"(GRANT .*?\bON)( FUNCTION| SEQUENCE)?\s+(\w[\w,\s]*?)\s+TO core_app", re.DOTALL)
IN = "5"
LIES_IN, PUT_ON = ("(SELECT k FROM generate_series(1, 999) k WHERE core_means(k::smallint) = '%s')" % means for means in ("lies_in", "package"))      # the database has the number of each
GIVES = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, core_link_of(core_right_of(%s))) ON CONFLICT DO NOTHING"
SECONDS = 120               # to load all of core/sql
_MADE: dict = {}            # folder -> the database the others are copied from. One in a process
_ONE = threading.Lock()


def fresh(name, up_to=None):
    """A new database called so; one of this name that is there goes. up_to: the last folder of core/sql/create/order that is loaded; None: all of them."""
    name = "stand_" + name + os.environ.get("RUN_TAG", "")
    with _ONE:
        if up_to not in _MADE: _MADE[up_to] = _make("stand_first_%s%s" % (up_to or "all", os.environ.get("RUN_TAG", "")), up_to)
        _anew(name, copy_of=_MADE[up_to])
    return Database(name)


class Database:
    def __init__(self, name):
        self.name = name
        self.owner = _connect(name)         # a superuser: past every wall, to put things there and to look

    @contextlib.contextmanager
    def as_caller(self, account, **said):
        """One write, as the API makes it: as the user of the API, and who acts is said first. said: the words of core_act_as; `through` is "browser" when
        nothing else is said."""
        said = {"account": account, "through": "browser", **said}
        with self.as_nobody_said() as write:
            write.execute("SELECT core_act_as(%s)" % ", ".join("%s => %%s" % name for name in said), tuple(said.values()))
            yield write

    @contextlib.contextmanager
    def as_nobody_said(self):
        """The same, and nobody says who acts."""
        with _connect(self.name) as connection:
            connection.execute("SET SESSION AUTHORIZATION core_app")
            with connection.transaction(): yield connection

    def installs_work(self, says):
        """A Package at «all» that says which Nodes are work, past every guard: without one nothing waits to be taken. It brings what such work stands on: a Kind for what was asked for,
        whose Nodes stay as they were made, and that what a person says of a job is decided."""
        brings = [{"kind": "GlobalDeclaration", "key": "work:made-up", "value": says}, {"kind": "Kind", "name": says["asked"]["kind"], "shape": "Kind/2", "fields": {}, "stays": True},
                  *([{"kind": "GlobalDeclaration", "key": "decided:" + says["said"]["kind"], "value": True}] if "said" in says else [])]
        with self.owner.transaction():
            self.owner.execute("SET LOCAL session_replication_role = replica")
            setup, *lines = [self.owner.execute("INSERT INTO node (body, by, owner, stands) VALUES (%s, %s, %s, %s) RETURNING id",
                                              (json.dumps(body), people.WORKER, people.WORKER, people.ALL)).fetchone()[0]
                           for body in ({"kind": "Setup", "name": "made-up"}, *brings)]
            for src, dst, kind in (*((line, setup, IN) for line in lines), (people.ALL, setup, PUT_ON)):
                self.owner.execute("INSERT INTO link (src, dst, kind, by) VALUES (%%s, %%s, %s, %%s)" % kind, (src, dst, people.WORKER))

    def lets(self, who, right, node):
        """From now on this one may see or change this one Node: it is shared with a closed Group made for that, kept by whoever owns the Node. Who may do so is not asked. -> that Group"""
        with self._by_itself() as write:
            [(owner, before)] = write.execute("SELECT owner, core_write_as(owner) FROM node WHERE id = %s", (node,)).fetchall()
            [(group,)] = write.execute("INSERT INTO node (body, stands, closed) VALUES ('{\"kind\": \"Group\"}', core_group_of_their_own(%s), true) RETURNING id", (owner,)).fetchall()
            write.execute(GIVES, (who, group, right))
            write.execute("INSERT INTO link (src, dst, kind) VALUES (%%s, %%s, %s)" % LIES_IN, (node, group))
            write.execute("SELECT core_write_as(%s)", (before,))
        return group

    def lets_no_more(self, who, node):
        """What `lets` gave them on this Node, and nothing else."""
        with self._by_itself() as write:
            write.execute("""DELETE FROM link l USING link s, node g WHERE s.src = %s AND core_means(s.kind) = 'lies_in' AND g.id = s.dst AND NOT g.body::jsonb ? 'name'
                                AND l.dst = g.id AND l.src = %s AND core_means(l.kind) = 'right'""", (node, who))

    @contextlib.contextmanager
    def _by_itself(self):
        """One write of the Brain itself, which asks nobody."""
        with self.owner.transaction():
            self.owner.execute("SET LOCAL ROLE core_owner")
            self.owner.execute("SELECT core_act_as(account => %s, through => 'worker')", (people.WORKER,))
            [(before,)] = self.owner.execute("SELECT core_begin_by_itself()").fetchall()
            yield self.owner
            self.owner.execute("SELECT core_end_by_itself(%s)", (before,))

    def together(self, jobs):
        """All begin at one moment. -> what each gave or raised, in the order given"""
        came, begin = [None] * len(jobs), threading.Barrier(len(jobs))

        def do(at, job):
            begin.wait(SECONDS)
            try: came[at] = job()
            except Exception as error: came[at] = error

        threads = [threading.Thread(target=do, args=one, daemon=True) for one in enumerate(jobs)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(SECONDS)
        if any(thread.is_alive() for thread in threads): raise AssertionError("one of them is still at it after %d seconds" % SECONDS)
        return came


def _connect(database): return postgres.connect(dbname=database)


def _anew(name, copy_of=None):
    with _connect("postgres") as server:
        server.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % postgres.name(name))
        server.execute("CREATE DATABASE %s" % postgres.name(name) + (" TEMPLATE %s" % postgres.name(copy_of) if copy_of else ""))


def _make(name, up_to):
    _anew(name)
    # Dana's address is not proved here: she keeps «all» because the people are put in below, with everybody else.
    how = ["--to", up_to] if up_to else []
    environment = {**os.environ, "FIRST_KEEPER_EMAIL": people.accounts()["Dana"]["email"]}
    made = subprocess.run([str(CREATE), *how, name], env=environment, capture_output=True, text=True, timeout=SECONDS)
    if made.returncode: raise AssertionError("core/sql could not be loaded: %s" % (made.stderr or made.stdout)[-2000:])
    with _connect(name) as owner:
        if up_to:
            with owner.transaction(): _let_the_api_in(owner)
        with owner.transaction(): _put_people_in(owner)
    return name


def _let_the_api_in(owner):
    """What the API may do stands in the last file of all, so where only a part is loaded it has no right yet. It gets those of that file whose functions and
    tables are there, and no other."""
    owner.execute("SET LOCAL ROLE core_owner")
    for said in re.sub("--.*", "", API_MAY_CALL.read_text(encoding="utf-8")).split(";"):
        said = said.strip()
        if said in ("", "SET ROLE core_owner"): continue
        found = A_RIGHT.fullmatch(said)
        if found is None: raise AssertionError("create/api-may-call.sql says what the stand cannot read: %s" % said[:200])
        gives, what, names = found.groups()
        look = "to_regproc" if what == " FUNCTION" else "to_regclass"
        there = [one for one in re.split(r"[\s,]+", names) if owner.execute("SELECT %s(%%s) IS NOT NULL" % look, (one,)).fetchone()[0]]
        if there: owner.execute("%s%s %s TO core_app" % (gives, what or "", ", ".join(there)))


def _put_people_in(owner):
    """By the functions and guards of the database, each Node written by whose it is: so all that the database makes from them is right too. Programs are not
    here: they come in by core_let_program, which gives them an id of its own."""
    everybody = people.accounts()
    owner.execute("SET LOCAL ROLE core_owner")
    owner.execute("SELECT core_act_as(account => %s, through => 'worker')", (people.WORKER,))

    [(before,)] = owner.execute("SELECT core_begin_by_itself()").fetchall()
    stands, rights, there = people.stands(), people.rights(), nodes.nodes()

    def write(by, id, body):
        owner.execute("SELECT core_write_as(%s)", (by,))
        owner.execute("INSERT INTO node (id, body, stands, closed) VALUES (%s, %s, coalesce(%s, core_group_of_their_own(%s)), %s)",
                      (id, json.dumps(body), stands.get(id), by, body["kind"] == "Group"))
        owner.execute("SELECT core_write_as(%s)", (people.WORKER,))

    for one in everybody.values():
        if one["kind"] != "person": continue
        write(one["id"], one["id"], {"kind": "User", "name": one["name"]})
        owner.execute("SELECT core_make_own_group(%s, true)", (one["id"],))
    for one in everybody.values():
        if one["kind"] != "group": continue
        keeper = next(line["who"] for line in rights if line["group"] == one["id"] and line["right"] == "keep")
        write(keeper, one["id"], {"kind": "Group", "name": one["name"]})
    for name in ("Plan", "Handbook"): write(there[name]["owner"], there[name]["id"], there[name]["body"])
    for line in rights: owner.execute(GIVES, (line["who"], line["group"], line["right"]))         # whoever made a Group keeps it already
    owner.execute("SELECT core_end_by_itself(%s)", (before,))
