"""Answers written by hand about what hardly comes through a door, and never by chance: an Account that has ended, a Right that is over, a Node in the place of a Group; who sees and changes an
Account; who is a guest; and every way in which a Group could lose its last Keeper. All of it is put in past the guards. A write is tried, and nothing of it is kept."""
import json
import threading
from uuid import NAMESPACE_URL, uuid5

from shared.postgres import Error, connect
from shared.stand import people
from shared.stand.database import fresh

SEE, CHANGE, KEEP, LIES_IN, NOTHING, INSTALLED = 2, 3, 4, 7, 11, 110
REFUSED, LAST_KEEPER = ("42501", "VX004", "23514"), ("23514", "last_keeper")      # 23514: what can never be, whoever writes it
TAKE = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
GIVE = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"


def main():
    database = holding("by_hand")
    wrong = [*only_in_database(database.owner), *on_an_account(database.owner), *keepers_who_go(database)]
    for line in wrong[:40]: print(line)
    return min(len(wrong), 100)


def holding(name):
    """A database in which nothing is asked at a write but what the rules say of Groups, Nodes and links."""
    database = fresh(name, up_to="access")
    database.owner.execute("SET statement_timeout = '5s'")
    for table in ("node", "link"): database.owner.execute("ALTER TABLE %s DISABLE TRIGGER USER" % table)
    for table, trigger in (("node", "c_new"), ("node", "c_rules_make"), ("node", "c_rules_move"),
                           ("node", "d_keeper_closed"), ("link", "c_guard"), ("link", "d_keeper_goes"), ("link", "d_keeper_until")):
        database.owner.execute("ALTER TABLE %s ENABLE TRIGGER %s" % (table, trigger))
    return database


def ids(part): return lambda name: str(uuid5(NAMESPACE_URL, "%s/%s" % (part, name)))


def own_group(base, person):
    """The Group this person has for themselves: the core finds it by its name."""
    return str(base.execute("SELECT core_id_of_key(%s, 'account-group:' || %s)", (person, person)).fetchone()[0])


def only_in_database(base):
    """What only a database can hold: somebody who ended, a Right that is over, two Rights at once, a Node for a Group and a Group for a Node."""
    id = ids("only in the database")
    with base.transaction():
        base.execute("SET LOCAL session_replication_role = replica")
        for name, kind, owner, stands, ended in [
            ("Company", "Group", None, None, False), ("Sales", "Group", None, "Company", False), ("Offer", "Note", None, "Sales", False), ("Nowhere", "Note", None, None, False),
            ("Shut", "Group", None, "Company", False), ("Inside", "User", None, None, False), ("Only", "User", None, None, False),
            ("Deleted", "Group", None, "Company", True), ("Under", "Group", None, "Deleted", False), ("Kept", "Note", None, "Deleted", False),
            ("Keeper", "User", None, None, False), ("Writer", "User", None, "Home", False), ("Late", "User", None, None, False), ("Left", "User", None, None, True),
            ("Orphan", "Program", "Left", None, False), ("Agent", "Program", "Writer", "Home", False), ("Of the agent", "Program", "Agent", None, False), ("Home", "Group", None, None, False)]:
            base.execute("INSERT INTO node (id, body, by, owner, stands, closed, ended) VALUES (%s, %s, %s, %s, %s, %s, CASE WHEN %s THEN 1 END)",
                         (id(name), json.dumps({"kind": kind}), people.ALL, id(owner or name), stands and id(stands), name in ("Shut", "Deleted", "Home"), ended))
        for src, dst, kind, over in [
            ("Keeper", "Company", KEEP, False), ("Inside", "Shut", KEEP, False), ("Inside", "Company", SEE, False), ("Writer", "Sales", SEE, False), ("Writer", "Sales", CHANGE, False), ("Late", "Sales", KEEP, True), ("Left", "Sales", KEEP, False),
            ("Orphan", "Sales", KEEP, False), ("Agent", "Sales", KEEP, False), ("Of the agent", "Sales", SEE, False), ("Company", "Sales", KEEP, False), ("Nowhere", "Sales", LIES_IN, False), ("Keeper", "Offer", KEEP, False),
            ("Writer", "Home", KEEP, False), ("Only", "Shut", KEEP, False), ("Only", "Deleted", KEEP, False), ("Deleted", "Sales", CHANGE, False), ("Kept", "Sales", LIES_IN, False)]:
            base.execute("INSERT INTO link (src, dst, kind, by, until) VALUES (%s, %s, %s, %s, CASE WHEN %s THEN now() - interval '1 day' END)", (id(src), id(dst), kind, people.ALL, over))
    for who, act, what, to, may in [
        ("Writer", "write", "Offer", None, True),           # of two Rights the higher one
        ("Late", "see", "Offer", None, False), ("Left", "see", "Offer", None, False), ("Orphan", "see", "Offer", None, False),
        ("Agent", "write", "Offer", None, True), ("Agent", "give", "Sales", "Agent", False), ("Of the agent", "see", "Offer", None, False),     # bound to a person, and to no agent
        ("Company", "see", "Offer", None, False), ("Offer", "see", "Offer", None, False),        # a Group has a Right for those in it, and asks nothing itself
        ("Keeper", "see", "Nowhere", None, True),           # it is found where it lies, though it stands nowhere
        ("Left", "see", "Company", None, False), ("Left", "see", "Keeper", None, False), ("Orphan", "see", "Company", None, False),      # who is no more sees no Group and no Account
        ("Offer", "see", "Company", None, False), ("Nobody", "see", "Company", None, False), ("Nobody", "see", "Keeper", None, False),  # nor does who is no Account
        ("Keeper", "see", "Sales", None, True), ("Keeper", "write", "Sales", None, True), ("Writer", "write", "Sales", None, False), ("Keeper", "delete", "Sales", None, True),      # what a Group is called only its Keeper changes
        ("Keeper", "see", "Shut", None, False), ("Keeper", "delete", "Shut", None, True), ("Inside", "see", "Shut", None, True), ("Inside", "decide", "Shut", None, True),      # a closed one by those in it
        ("Only", "see", "Shut", None, True), ("Only", "decide", "Shut", None, True), ("Only", "see", "Company", None, False), ("Keeper", "see", "Company", None, True),      # also who sees nothing around it
        ("Keeper", "see", "Writer", None, True), ("Keeper", "write", "Writer", None, False), ("Writer", "see", "Keeper", None, False),      # an Account where it was given a Right, and not by one from around
        ("Keeper", "see", "Late", None, False), ("Keeper", "see", "Left", None, True),           # only while that Right lasts, and as any Node that has ended
        ("Only", "see", "Deleted", None, True), ("Only", "decide", "Deleted", None, False), ("Only", "write", "Offer", None, False), ("Only", "see", "Under", None, False),      # that it was deleted
        ("Keeper", "see", "Deleted", None, False), ("Keeper", "delete", "Deleted", None, True), ("Keeper", "see", "Kept", None, False), ("Writer", "see", "Kept", None, False),
        ("Keeper", "give", "Sales", "Writer", True), ("Writer", "give", "Sales", "Late", False), ("Keeper", "make", None, "Offer", False), ("Keeper", "make", None, "Sales", True),
        ("Writer", "take", "Sales", "Writer", True), ("Left", "take", "Sales", "Left", False), ("Writer", "take", "Sales", "Keeper", False),
        ("Agent", "take", "Sales", "Agent", False), ("Writer", "take", "Sales", "Agent", True),      # an agent gives up nothing by itself, and its person keeps it
        ("Writer", "use", "Offer", None, True), ("Writer", "show", "Offer", None, False), ("Keeper", "show", "Offer", None, True),
        ("Keeper", "decide", "Company", None, True), ("Writer", "decide", "Sales", None, False),
        ("Keeper", "take", "Company", "Offer", True), ("Writer", "take", "Company", "Offer", False), ("Writer", "take", "Company", "Sales", False),
        ("Keeper", "burn", "Sales", None, False)]:
        answer = base.execute("SELECT core_has(%s::uuid, %s, %s::uuid, %s::uuid)", (id(who), act, what and id(what), to and id(to))).fetchone()[0]
        if answer is not may: yield "%s, %s %s %s: %s" % (who, act, what, to or "", answer)
    found = {(str(account), right) for _, account, right in base.execute("SELECT * FROM core_who_is_in(ARRAY[%s::uuid])", (id("Sales"),)).fetchall()}
    # Inside only sees in Company; but Company keeps Sales, and who is in a Group has what it was given
    if found != {(id("Keeper"), 3), (id("Inside"), 3), (id("Writer"), 2), (id("Agent"), 2)}: yield "in Sales are %s" % found
    for through, act, what, to, other, passes in [
        ("browser", "give", "Sales", None, "Writer", 1), ("browser", "give", "Sales", None, "Late", 0),         # in Sales already; and one whose Right is over is asked again
        ("browser", "give", "Sales", None, "Offer", 0), ("browser", "give", "Offer", None, "Writer", 0),        # a Node has no Right, and there is none on a Node
        ("browser", "share", "Offer", "Company", None, 1), ("browser", "share", "Offer", "Nowhere", None, 0), ("browser", "move", "Offer", "Company", None, 1),
        ("browser", "write", None, "Nowhere", None, 0), ("browser", "make", None, "Offer", None, 0),
        ("automation", "write", None, "Sales", None, 0), ("automation", "give", "Sales", None, "Writer", 0), ("automation", "share", "Offer", "Company", None, 0)]:       # a Package only reads and writes, and where no one Group is named in which it works it only looks
        answer = written(base, id("Keeper"), act, what and id(what), to and id(to), other and id(other), 3, through)
        if answer != passes: yield "%s by %s, %s %s %s: %s" % (act, through, what or "", to or "", other or "", answer)


def on_an_account(base):
    """On an Account nobody has more than see but itself, and a person on their agents. And who is a guest."""
    by_name = ids("on an Account")
    homes = {"Home of " + who: own_group(base, by_name(who)) for who in ("Pia", "Held", "Gus", "Helper", "Aide", "Idle")}

    def id(name): return homes.get(name) or by_name(name)
    with base.transaction():
        base.execute("SET LOCAL session_replication_role = replica")
        for name, kind, owner, stands, closed in [
            *(("Home of " + who, "Group", None, around and "Home of " + around, True) for who, around in (("Pia", None), ("Held", None), ("Gus", None), ("Helper", "Pia"), ("Aide", "Held"), ("Idle", "Pia"))), ("Desk", "Group", None, None, False), ("Crew", "Group", None, None, False),
            ("Around", "Group", None, None, False), ("A", "Group", None, "Around", True), ("B", "Group", None, None, False), ("Inner", "Group", None, "Home of Gus", False),
            *((who, "User", None, "Home of " + who, False) for who in ("Pia", "Held", "Gus")),             *((who, "User", None, None, False) for who in ("Holder", "Writer", "Tess", "Bea", "Ben", "Cid")),
            *((who, "Program", person, "Home of " + who, False) for who, person in (("Helper", "Pia"), ("Aide", "Held"), ("Idle", "Pia")))]:
            body = {"kind": kind}
            base.execute("INSERT INTO node (id, body, by, owner, stands, closed) VALUES (%s, %s, %s, %s, %s, %s)", (id(name), json.dumps(body), people.ALL, id(owner or name), stands and id(stands), closed))
        base.execute("INSERT INTO node (id, body, by, owner, stands) VALUES (%s, '{\"kind\": \"Note\"}', %s, %s, %s)", (id("For all"), people.ALL, people.ALL, people.ALL))
        base.execute("INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, %s, %s)", (id("Pia"), people.ALL, SEE, people.ALL))
        for src, dst, kind in [
            *((home[len("Home of "):], home, KEEP) for home in homes), ("Pia", "Home of Helper", KEEP), ("Held", "Home of Aide", KEEP), ("Pia", "Home of Idle", KEEP), ("Helper", "Home of Pia", CHANGE), ("Holder", "Desk", KEEP), ("Writer", "Crew", CHANGE),
            ("Held", "Desk", SEE), ("Held", "Desk", NOTHING), ("Gus", "Inner", KEEP), ("Tess", "Crew", SEE),
            ("B", "A", SEE), *((who, "B", KEEP) for who in ("Bea", "Ben", "Cid")), ("Bea", "A", NOTHING), ("Cid", "A", NOTHING), ("Cid", "Around", KEEP)]:
            base.execute("INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, %s, %s)", (id(src), id(dst), kind, people.ALL))
    for who, what, right in [
        ("Helper", "Pia", 1),      # an agent that may change in its person's own Group; and every agent its person, who keeps the Group it has
        ("Pia", "Pia", 3), ("Pia", "Helper", 3), ("Pia", "Idle", 3), ("Held", "Held", 3), ("Held", "Aide", 3),
        ("Helper", "Helper", 3), ("Aide", "Aide", 3), ("Idle", "Idle", 3),      # an agent keeps its own Group, also where it has no Right anywhere else; that it changes nothing there is its key
        ("Idle", "Pia", 1), ("Writer", "Pia", 0), ("Gus", "For all", 0), ("Tess", "For all", 0), ("Pia", "For all", 1)]:
        found = base.execute('SELECT coalesce((SELECT f."right" FROM core_rights_on(%s::uuid, ARRAY[%s::uuid]) f), 0)', (id(who), id(what))).fetchone()[0]
        if found != right: yield "%s has %s on %s, and not %s" % (who, found, what, right)
    for who, act, what, to, may in [
        ("Helper", "write", "Pia", None, False), ("Held", "write", "Held", None, True), ("Helper", "write", "Helper", None, True),
        ("Held", "take", "Desk", "Held", True),                                 # one's own Right anybody gives up, whatever limit holds them
        ("Bea", "take", "A", "B", True), ("Ben", "take", "A", "B", True), ("Cid", "take", "A", "B", True)]:       # a Group one keeps, out of wherever it was given something
        answer = base.execute("SELECT core_has(%s::uuid, %s, %s::uuid, %s::uuid)", (id(who), act, id(what), to and id(to))).fetchone()[0]
        if answer is not may: yield "%s, %s %s %s: %s" % (who, act, what, to or "", answer)
    for who, guest in [("Gus", True), ("Tess", True), ("Pia", False)]:          # whoever has no Right in the whole Brain
        answer = base.execute("SELECT core_is_guest(%s::uuid)", (id(who),)).fetchone()[0]
        if answer is not guest: yield "%s is a guest: %s" % (who, answer)


def keepers_who_go(database):
    """Every way in which a Group could be left without a Keeper, one open and one closed, and two who go at once."""
    id, base = ids("keepers who go"), database.owner
    with base.transaction():
        base.execute("SET LOCAL session_replication_role = replica")
        for name, kind, stands, closed in [
            ("Company", "Group", None, True), ("Sales", "Group", "Company", True), ("Team", "Group", "Sales", False), ("Desk", "Group", "Sales", False),
            ("Heads", "Group", None, True), ("Board", "Group", None, True), ("Pair", "Group", None, True), ("Brought", "Group", "Sales", True), ("Shelf", "Group", "Sales", True),
            ("Package", "Setup", None, False), *((who, "User", None, False) for who in ("Keeper", "Ann", "Bert", "Writer", "Pia", "Pit"))]:
            body = {"kind": kind, **({"owns": [id("Brought")]} if name == "Package" else {})}
            base.execute("INSERT INTO node (id, body, by, owner, stands, closed) VALUES (%s, %s, %s, %s, %s, %s)", (id(name), json.dumps(body), people.ALL, id(name), stands and id(stands), closed))
        for src, dst, kind, until in [
            ("Keeper", "Company", KEEP, None), ("Ann", "Sales", KEEP, None), ("Bert", "Sales", KEEP, "1 day"), ("Writer", "Sales", CHANGE, None), ("Ann", "Team", KEEP, None),
            ("Ann", "Heads", KEEP, None), ("Heads", "Board", KEEP, None), ("Ann", "Shelf", KEEP, None), ("Sales", "Package", INSTALLED, None),
            ("Pia", "Pair", KEEP, None), ("Pit", "Pair", KEEP, None)]:
            base.execute("INSERT INTO link (src, dst, kind, by, until) VALUES (%s, %s, %s, %s, now() + %s::interval)", (id(src), id(dst), kind, people.ALL, until))
    until = "UPDATE link SET until = now() + interval '1 day' WHERE src = %s AND dst = %s AND kind = %s"
    closed, moved = "UPDATE node SET closed = %s WHERE id = %s", "UPDATE node SET stands = %s WHERE id = %s"
    for says, who, writes, passes in [
        ("leaves, and the other one keeps it until a day", "Ann", [(TAKE, (id("Ann"), id("Sales"), KEEP))], 0),
        ("is taken out by the one who keeps it until a day", "Bert", [(TAKE, (id("Ann"), id("Sales"), KEEP))], 0),
        ("gives the own Right a last day", "Ann", [(until, (id("Ann"), id("Sales"), KEEP))], 0),
        ("is taken out by them, who name the next for longer than they keep it themselves", "Bert", [(TAKE, (id("Ann"), id("Sales"), KEEP)), (GIVE, (id("Writer"), id("Sales"), KEEP))], 0),
        ("names the next and leaves", "Ann", [(GIVE, (id("Writer"), id("Sales"), KEEP)), (TAKE, (id("Ann"), id("Sales"), KEEP))], 1),
        ("leaves an open Group, which the Keeper of the one around keeps", "Ann", [(TAKE, (id("Ann"), id("Team"), KEEP))], 1),
        ("closes an open Group that only those around keep", "Ann", [(closed, (True, id("Desk")))], 0),
        ("closes an open Group they keep themselves", "Ann", [(closed, (True, id("Team")))], 1),
        ("leaves the Group by which another is kept", "Ann", [(TAKE, (id("Ann"), id("Heads"), KEEP))], 0),
        ("moves what a Package brought", "Ann", [(moved, (id("Team"), id("Brought")))], 0), ("moves another Group", "Ann", [(moved, (id("Team"), id("Shelf")))], 1),
        ("opens what a Package brought", "Ann", [(closed, (False, id("Brought")))], 0), ("opens another Group", "Ann", [(closed, (False, id("Shelf")))], 1)]:
        def all_of_it():
            for write in writes: base.execute(*write)
            return 1
        answer = tried(base, all_of_it, account=id(who), through="browser", fresh=True)
        if answer != passes: yield "%s %s: %s" % (who, says, answer)
    for question, should in [
        (("SELECT core_left_without_keeper(%s::uuid[], ARRAY[%s::uuid])", ([id("Sales"), id("Team"), id("Board"), id("Pair")], id("Ann"))), {id("Sales"), id("Team"), id("Board")}),
        (("SELECT core_left_without_keeper(%s::uuid[])", ([id("Sales"), id("Team"), id("Board"), id("Pair")],)), set())]:
        found = {str(row[0]) for row in base.execute(*question).fetchall()}
        if found != should: yield "%s gives %s" % (question[0], found)
    both_wrote = threading.Barrier(2)

    def leaves(who):
        with connect(dbname=database.name) as own, own.transaction():
            own.execute("SELECT core_act_as(account => %s, through => 'browser', fresh => true)", (id(who),))
            own.execute(TAKE, (id(who), id("Pair"), KEEP))
            both_wrote.wait(30)                                 # so neither is done before the other has begun

    came = database.together([lambda who=who: leaves(who) for who in ("Pia", "Pit")])
    if sorted((one is None, getattr(one, "sqlstate", None), getattr(one, "detail", None)) for one in came) != [(False, *LAST_KEEPER), (True, None, None)]:
        yield "of two Keepers who leave at once %s" % came


class NothingIsKept(Exception): pass


def tried(base, writes, **said):
    """What `writes` gives, or 0 when it is refused. said: who writes, in the words of core_act_as."""
    try:
        with base.transaction():
            base.execute("SELECT core_act_as(%s)" % ", ".join("%s => %%s" % word for word in said), tuple(said.values()))
            came = writes()
            base.execute("SET CONSTRAINTS ALL IMMEDIATE")       # what is asked at the end of a write is asked here
            raise NothingIsKept
    except NothingIsKept: return came
    except Error as no:
        if no.sqlstate not in REFUSED: raise
        return 0


def written(base, account, act, what, to, other, right, through):
    """Does this write pass: 0 or 1."""
    line, new = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", "INSERT INTO node (body, owner, stands) VALUES (%s, %s, %s)"
    sql, given = {
        "give": (line, (other, what, right + 1)), "share": (line, (what, to, LIES_IN)), "move": ("UPDATE node SET stands = %s WHERE id = %s", (to, what)),
        "make": (new, (json.dumps({"kind": "Group"}), account, to)), "write": (new, (json.dumps({"kind": "Note"}), account, to))}[act]

    def writes():
        base.execute(sql, given)
        return 1
    return tried(base, writes, account=account, through=through, fresh=True if through == "browser" else None, automation=json.dumps({}) if through == "automation" else None)


if __name__ == "__main__":
    raise SystemExit(main())
