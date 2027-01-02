"""How does made-up data come into a Brain?   Written by the owner of the tables, in bulk, and with each person as the one who acts. Runs beside the Brain."""
import hashlib
import json
import os
import uuid

from shared import postgres

NODE = "INSERT INTO node (id, body) VALUES (%s, %s)"


def made_id(what, *n):
    """The id of a made Node, known without asking: the layout of an id made from a name, so that it never meets one that has a time in it."""
    h = bytearray(hashlib.sha256(("made:%s:%s" % (what, ":".join(map(str, n)))).encode()).digest()[:16])
    h[6], h[8] = (h[6] & 15) | 128, (h[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(h)))


class Writer:
    """One connection, that writes as whichever person is named. A few rows to a write: the Brain locks for each Right until the end of the
    write, so two writers with many records each would wait for one another."""
    ROWS = 5

    def __init__(self):
        self.c = postgres.connect(os.environ["MIGRATE_DSN"], keeps=True)
        self.c.execute("SET ROLE core_owner")

    def write(self, who, *steps, by_itself=False):
        """One write of this person. Each step: (statement, its rows). by_itself: signed by them, and nobody is asked, as where a Node is put into a Group under an id that is known."""
        while True:
            try:
                with self.c.transaction():
                    self.c.execute("SELECT core_act_as(account => %s, through => 'browser')", (who,))
                    if by_itself: self.c.execute("SELECT core_begin_by_itself()")
                    for statement, rows in steps:
                        for row in rows: self.c.execute(statement, row)
                return
            except postgres.Error as no:
                if no.sqlstate not in ("40P01", "40001"): raise         # another writer was in the way: once more

    def each(self, who, statement, rows, **how):
        for at in range(0, len(rows), self.ROWS):
            self.write(who, (statement, rows[at:at + self.ROWS]), **how)

    def account(self, id, name):
        """An Account is its own Node, and wrote itself. With it comes the Group they have for themselves."""
        with self.c.transaction():
            self.c.execute("SELECT core_act_as(account => core_worker_account(), through => 'worker')")
            self.c.execute("SELECT core_write_as(%s)", (id,))
            self.c.execute("SELECT core_begin_by_itself()")
            self.c.execute(NODE, (id, json.dumps({"kind": "User", "name": name})))
            self.c.execute("SELECT core_make_own_group(%s, true)", (id,))

    def first_keeper(self, address):
        """Whoever proves the address the Brain was made with keeps it, as at their first sign-in. Nothing is installed for everybody before, and a key of
        the machine is made only for an address that somebody proved -> their Account"""
        first = made_id("person", "keeper")
        self.account(first, "Keeper")
        with self.c.transaction():
            self.c.execute("SELECT core_act_as(account => core_worker_account(), through => 'signin')")
            if self.c.execute("SELECT core_first_keeper(%s, %s)", (first, address)).fetchone() != (True,): raise RuntimeError("nobody keeps this Brain")
            self.c.execute("SELECT core_came_for(%s, %s)", (address, first))
        return first
