"""A release asks for a right on a record in a group's key space, which its holder has already as a member of that group
(core/sql/packages/apply.sql, core_apply_diff): the release goes in though the operator has no right on the record to give, and writes no
link. Once the holder left the group, or the group has another right than the one asked, the grant is missing again."""

from lib import *
import json

C = Checks(); J = json.dumps; DB = "core_release_through_group"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9971, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
WORKER = str(w.person(9972, J({"kind": "Person", "name": "worker"})))
GROUP = str(w.one("SELECT core_key_id_of(%s, 'keepers')", (OP,)))
SEEN = [{"kind": "see", "holder": ALL}]


def release(v, right="change", holder=WORKER, members=()):
    s = "setup:Notes:%d" % v; rel = "Notes@%d.0.0" % v
    return [{"package": "Notes", "scope": "all", "version": "%d.0.0" % v, "records": [
        {"key": s, "body": {"kind": "Setup", "name": "Notes", "version": v, "shape": "Setup/1", "owns": ["keepers"], "holds": [GROUP]}, "grants": SEEN},
        {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": "Notes", "version": "%d.0.0" % v, "digest": rel, "types": [], "names": {}, "members": list(members), "public": [], "contributions": [], "uses": {}},
         "grants": SEEN},
        {"key": "installed:notes", "body": {"kind": "Installed", "package": "Notes", "version": "%d.0.0" % v, "release": rel, "digest": rel}, "grants": SEEN},
        {"key": "keepers", "body": {"kind": "Group", "name": "Keepers"}, "grants": SEEN},
        {"key": "kept", "space": "keepers", "body": {"kind": "Collection", "name": "Kept"},
         "grants": SEEN + [{"kind": right, "holder": holder}]}]}]


ONLY = "ARRAY['new', 'changed', 'gone', 'gains', 'loses']"
put = lambda rel: w.run(OP, "SELECT core_apply(%%s::json, only_these => %s)" % ONLY, (J(rel),))


def refused(rel):
    """what the brain says when it does not take it; "" when it did"""
    try:
        put(rel)
    except Exception as e:
        return str(e)
    return ""


rights = lambda: sorted((str(s), k) for s, k in w.rows("SELECT src, kind FROM link WHERE dst = '%s' AND kind IN (2, 3)" % KEPT))
may = lambda who: w.may(who, KEPT, 3)

put([dict(release(1)[0], records=release(1)[0]["records"][:4])])
w.link(OP, OP, GROUP, 1); w.join(OP, WORKER, GROUP)
put(release(2))
KEPT = str(w.one("SELECT core_space_key_id('%s', 'kept')" % GROUP))
C.add("a record this release makes gets the grant it asks", (WORKER, 3) in rights() and (GROUP, 3) in rights(), rights())

# as a record stands that was there before its package: the group alone holds it, and whoever installs is not in the group
w.unlink(OP, WORKER, KEPT, 3); w.unlink(OP, OP, GROUP, 1)
before = rights()
everybody = lambda: sorted((str(who), k, w.may(who, KEPT, k)) for (who,) in w.rows("SELECT id FROM node WHERE b2_json(body)->>'kind' IN ('Person', 'Group')") for k in (2, 3))
could = everybody()
C.add("the holder has the right through the group, and who installs has none", may(WORKER) and not may(OP), before)
put(release(3))
C.add("the release goes in, and writes no link", rights() == before and w.one("SELECT count(*) FROM node WHERE b2_json(body)->>'release' = 'Notes@3.0.0'") == 1, rights())
C.add("nobody may do more with the record after the release than before, nor less", everybody() == could, everybody())
C.add("another holder, who is not in the group, is still missing: refused", "may not add this link" in refused(release(4, holder=str(w.person(9973, J({"kind": "Person", "name": "Ana"}))))))



def made(change, was):
    """the group's right on the record, as it might have been given (written by the owner, past the walls)"""
    w.su.execute("SET session_replication_role = replica")
    w.su.execute("UPDATE link SET %s WHERE src = '%s' AND dst = '%s' AND kind = %d" % (change, GROUP, KEPT, was))
    w.su.execute("SET session_replication_role = origin")


was = w.one("SELECT body FROM node WHERE b2_json(body)->>'kind' = 'PackageRelease' AND b2_json(body)->>'version' = '3.0.0'")
says = lambda body: (w.su.execute("SET session_replication_role = replica"), w.su.execute("UPDATE node SET body = %s WHERE id = core_key_id_of(%s, 'release:Notes@3.0.0')", (body, OP)),
                     w.su.execute("SET session_replication_role = origin"))
says(J(dict(json.loads(was), members=[["worker", "keepers"]])))
w.su.execute("SET session_replication_role = replica")
w.su.execute("INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('op', 'key.alias', 'key', 'worker'), 'core', %s", (WORKER, OP))
w.su.execute("SET session_replication_role = origin")
w.run_owner(OP, "SELECT core_node_key_repair()")           # and its name row, as the trigger past which it was written would keep it
C.add("the name written past the triggers is in the names as in the history", w.one("SELECT core_node_key_check()") == 0)
C.add("a membership that the release in force made, and this one does not name, ends with it and does not count: refused", "may not add this link" in refused(release(4)))
says(was)
made("until = now() - interval '1 minute'", 3)
C.add("a right of the group whose time is over does not count: refused", "may not add this link" in refused(release(4)))
made("until = NULL, kind = 2", 3)
C.add("a group that only sees it does not give the change that is asked: refused", "may not add this link" in refused(release(4)))
made("kind = 3", 2)
made("until = now() - interval '1 minute'", 3)
C.add("when the group's right on the record ends, the holder's ends with it", not may(WORKER))
made("until = NULL", 3)
C.add("and it is there while the group has it", may(WORKER))
w.unlink(OP, WORKER, GROUP, 1)
C.add("when the holder leaves the group, the right ends too", not may(WORKER))
C.add("a holder who left the group is missing again: refused", "may not add this link" in refused(release(4)))
C.add("nothing of the refused releases stays", rights() == before and w.one("SELECT count(*) FROM node WHERE body LIKE '%%Notes@4.0.0%%'") == 0, rights())
finish("release_right_through_group", C, "a right that its holder has through the group of a record's key space is not given a second time")
