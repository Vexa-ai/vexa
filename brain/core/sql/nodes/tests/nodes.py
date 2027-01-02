"""The nodes alone, on the story of nodes.txt: made, changed, tied and named through the doors of nodes and its tables. With nothing loaded that comes after it. Everybody in the
story may do all of it, for what nobody may is tried in access."""
import functools
import json
import pathlib

from acting import as_account, make_account, wrong_rows
from shared import postgres
from shared.stand.people import WORKER
from shared.stand.database import play

SEE, IN = 2, 5
SAID = """SELECT coalesce(string_agg(concat(
    CASE f.body->>'op' WHEN 'node.create' THEN 'made' WHEN 'node.edit' THEN 'changed' WHEN 'link.add' THEN 'tied' WHEN 'link.remove' THEN 'untied' ELSE f.body->>'op' END,
    ' by ', b.body::jsonb->>'name', ', before it: ' || (f.before::jsonb->>'text'), CASE WHEN f.body->'lapsed' = 'true' THEN ', and it has run out' END), '; ' ORDER BY f.id), 'nothing')
  FROM fact f JOIN node b ON b.id = f.by WHERE f.node = %s AND f.source = 'core'"""
WHERE = """SELECT coalesce(string_agg(n.body::jsonb->>'name', ', ' ORDER BY n.body::jsonb->>'name'), 'nowhere')
  FROM inside i JOIN node n ON n.id = i.within WHERE i.node = %s"""
UNTOLD = "SELECT coalesce(string_agg(kind::text, ', '), 'nothing') FROM link WHERE dst = %s AND until < now() AND NOT told"
SET_BY = """SELECT string_agg(concat(b.body::jsonb->>'name', ' ', coalesce(f.body->>'value', 'nothing')), ', ' ORDER BY f.id) FROM fact f JOIN node b ON b.id = f.by
  WHERE f.source = 'setting' AND f.body->>'key' = %s"""
EDIT = "UPDATE node SET body = jsonb_set(body::jsonb, '{text}', to_jsonb(%s::text))::text, rev = rev + 1 WHERE id = %s"
READ_AT_ONE = "UPDATE node SET body = body || ' ', rev = 2 WHERE id = %s AND rev = 1"
TIE, UNTIE = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
SEEN_ONCE = "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, now() - interval '1 hour')"
KEEP_TOGETHER = """INSERT INTO link (src, dst, kind) SELECT p.id, g.id, 4 FROM node p JOIN node g ON g.id = core_all_group() OR g.id = core_group_of_their_own(g.owner)
  WHERE p.kind = 'User' ON CONFLICT DO NOTHING"""
MAKE = "SELECT created FROM core_make_at(%s, %s)"
KEEP = "SELECT core_save_answer(%s, %s, %s::jsonb)"
ALSO_CALL = "SELECT core_add_fact(%s, 'key.alias', jsonb_build_object('key', %s::text))"
THESE = "1" * 64                                      # the hash of what was asked
REFUSED = ("42501", "23514", "23505")                 # the database said no; anything else is a fault


def text(name): return json.dumps({"name": name, "text": "one"})
def first(answer): return answer.fetchone()[0] if answer.description else answer.rowcount > 0


class Story:
    """The people and Nodes of the story, by their names. Everything is done by whoever stands at the front of the line."""

    def __init__(a, database): a.database, a.owner, a.ids = database, database.owner, {}

    def ask(a, who, sql, *values):
        """one write -> its first value, else whether it changed a row"""
        with as_account(a.owner, a.ids[who]) as c: return first(c.execute(sql, values))

    def do(a, who, sql, *values, otherwise="it was not done"):
        """the same, in the words of the story"""
        answer = a.ask(who, sql, *values)
        return "yes" if answer is True else otherwise if answer is False else answer

    def tries(a, who, words, sql, *values):
        """one write -> yes, or the word for the code it was refused with"""
        try: a.ask(who, sql, *values)
        except postgres.Error as e:
            if e.sqlstate in words: return words[e.sqlstate]
            raise
        return "yes"

    def together(a, *jobs):
        """each job (who, sql, values) on a connection of its own, all at the same moment -> how many did it. Whoever hears «start again» does, as the API does it"""
        def one(own, who, sql, values, again=False):
            try:
                with as_account(own, a.ids[who]) as c: return first(c.execute(sql, values)) is not False
            except postgres.Error as no:
                if again or no.sqlstate != "40001": raise
            return one(own, who, sql, values, again=True)

        connections = [postgres.connect(dbname=a.database.name) for _ in jobs]
        try: came = a.database.together([functools.partial(one, own, *job) for own, job in zip(connections, jobs)])
        finally:
            for own in connections: own.close()
        faults = [e for e in came if isinstance(e, Exception) and getattr(e, "sqlstate", None) not in REFUSED]
        return repr(faults[0]) if faults else ("none", "one of them", "both")[came.count(True)]


def comes_in(a, who):
    """and everybody who is there keeps the whole Brain, and the Group that each has for themselves"""
    a.ids[who] = make_account(a.owner, who)
    with as_account(a.owner, WORKER, "worker") as c:
        c.execute("SELECT core_begin_by_itself()")
        c.execute(KEEP_TOGETHER)
    return "yes"


def makes(a, who, name, key=None, body=None, within=None):
    with as_account(a.owner, a.ids[who]) as c: a.ids[name], made = c.execute("SELECT id, created FROM core_make_at(%s, %s, %s)", (key, body or text(name), a.ids[within] if within else None)).fetchone()
    return "yes" if made else "it was there already"


def writes_and_asks(a, who, name, in_a_part=None):
    """in a part: after a savepoint, as PL/pgSQL writes within BEGIN ... EXCEPTION"""
    with as_account(a.owner, a.ids[who]) as c:
        if in_a_part: c.execute("SAVEPOINT part")
        a.ids[name] = first(c.execute("SELECT id FROM core_make_at(NULL, %s)", (text(name),)))
        if in_a_part: c.execute("RELEASE SAVEPOINT part")
        return "yes" if first(c.execute("SELECT core_made_here(%s)", (a.ids[name],))) else "it was not"


def comes_only(a, who, how, name):
    """comes to look, or to try, and writes a Node"""
    way = {"look": {"only_look": True}, "try": {"through": "tries"}}[how]
    before = a.owner.execute("SELECT count(*) FROM node").fetchone()[0]
    try:
        with as_account(a.owner, a.ids[who], **way) as c: c.execute(MAKE, (None, text(name)))
    except postgres.Error as e:
        if e.sqlstate != "25006": raise
        stays = a.owner.execute("SELECT count(*) FROM node").fetchone()[0] - before
        return "it stays" if stays else "it is taken back at the end" if "only tried" in e.says else "it cannot write"
    return "yes"


def ends(a, who, name):
    with as_account(a.owner, a.ids[who]) as c:
        why = first(c.execute("SELECT core_add_fact(%s, 'node.end', jsonb_build_object('reason', 'done'))", (a.ids[name],)))
        c.execute("UPDATE node SET ended = %s WHERE id = %s", (why, a.ids[name]))
    return "yes"


def takes_away(a, who, name):
    """as an erase does it, for nobody else takes a Node away for good"""
    with as_account(a.owner, a.ids[who]) as c:
        c.execute("SELECT core_mark('erase')")
        c.execute("DELETE FROM node WHERE id = %s", (a.ids[name],))
    return "yes"


def leads_to(a, who, key):
    found = a.ask(who, "SELECT core_node_at(%s)", key)
    return next((name for name, id in a.ids.items() if id == found), "nothing")


def answer_under(a, who, number):
    kept = a.ask(who, "SELECT core_answer_of(%s)", number)
    return kept["answer"][0] if kept else "none"


def reads(a, who, key, name=None):
    try: return json.dumps(a.ask(who, "SELECT core_setting(%s, %s)", key, a.ids[name] if name else None))
    except postgres.Error as e:
        if e.sqlstate != "22023": raise
        return "there is none"


def sets(a, who, key, value, name=None, whom=None):
    at, one = (a.ids[name] if name else None for name in (name, whom))
    return a.tries(who, {"22023": "not a value of it"}, "SELECT core_set_setting(%s, %s::jsonb, %s, %s)", key, value, at, one)


def brings(a, who, name, key, usual, own, group):
    """a Package of this name at this Group or at «all», with one Setting in it: what an install writes"""
    says = {"kind": "Setting", "key": key, "type": "number", "usual": int(usual), "says": key, "risks": "none", **({"own_value": True} if own else {})}
    with as_account(a.owner, a.ids[who]) as c:
        package, setting = (first(c.execute("SELECT id FROM core_make_at(NULL, %s)", (json.dumps(body),))) for body in ({"kind": "Setup", "name": name}, says))
        c.execute(TIE, (setting, package, IN))
        c.execute(TIE, (a.ids[group] if group else first(c.execute("SELECT core_all_group()")), package, 110))
        a.ids[name] = package
    return "yes"


def notes(a, who, *then):
    """what this write noted, asked in this write"""
    with as_account(a.owner, a.ids[who]) as c:
        for sql in ("SELECT core_mark('erase')", *then): c.execute(sql)
        return "yes" if first(c.execute("SELECT core_marked('erase')")) else "it was not noted"


VERBS = {
    r"comes in": comes_in,
    r"says a second time who acts": lambda a, who: a.do(who, "SELECT core_act_as(%s, 'browser')", a.ids[who]),
    r"writes (.+?)( in a part of the write)?, and asks whether it was made in this write": writes_and_asks,
    r"asks whether (.+) was made in this write": lambda a, who, name: a.do(who, "SELECT coalesce(core_made_here(%s), false)", a.ids[name], otherwise="it was not"),
    r"writes (.+)": makes,
    r"founds (\w+)(?: in (\w+))?": lambda a, who, name, within: makes(a, who, name, body=json.dumps({"kind": "Group", "name": name}), within=within),
    r"tries to write (.+)": lambda a, who, name: a.tries(who, {"VX007": "can act no more"}, MAKE, None, text(name)),
    r"comes only to (look|try), and writes (.+)": comes_only,
    r"changes (.+) to (\w+)": lambda a, who, name, words: a.do(who, EDIT, words, a.ids[name]),
    r"hands (.+) to (\w+)": lambda a, who, name, whom: a.do(who, "UPDATE node SET owner = %s WHERE id = %s", a.ids[whom], a.ids[name]),
    r"ends (.+)": ends,
    r"looks at what happened to (.+)": lambda a, who, name: a.do(who, SAID, a.ids[name]),
    r"looks where (.+) lies": lambda a, who, name: a.do(who, WHERE, a.ids[name]),
    r"lets (\w+) see (.+) until an hour ago": lambda a, who, whom, name: a.do(who, SEEN_ONCE, a.ids[whom], a.ids[name], SEE),
    r"asks what of (.+) is still to be told": lambda a, who, name: a.do(who, UNTOLD, a.ids[name]),
    r"puts (.+) in (.+)": lambda a, who, name, box: a.do(who, TIE, a.ids[name], a.ids[box], IN),
    r"gives (.+) a Right in (.+)": lambda a, who, name, group: a.do(who, TIE, a.ids[name], a.ids[group], SEE),
    r"takes (.+) out of (.+)": lambda a, who, name, box: a.do(who, UNTIE, a.ids[name], a.ids[box], IN),
    r"takes (.+) away for good": takes_away,
    r"counts what is wrong with the nesting": lambda a, who: wrong_rows(a.owner),
    r"and (\w+) put (.+) in (.+) and (.+) in (.+) at the same moment": lambda a, who, other, n, m, o, p: a.together((who, TIE, (a.ids[n], a.ids[m], IN)), (other, TIE, (a.ids[o], a.ids[p], IN))),
    r"and (\w+) change (.+) at the same moment": lambda a, who, other, name: a.together((who, READ_AT_ONE, (a.ids[name],)), (other, READ_AT_ONE, (a.ids[name],))),
    r"makes (.+) at the name (\w+) twice at the same moment": lambda a, who, name, key: a.together(*[(who, MAKE, (key, text(name)))] * 2),
    r"makes (.+) at the name (\w+)": makes,
    r"also calls (.+) by the name (\w+)": lambda a, who, name, key: a.tries(who, {}, ALSO_CALL, a.ids[name], key),
    r"asks what the name (\w+) leads to": leads_to,
    r"keeps the answer (\w+) under (\S+) twice at the same moment": lambda a, who, answer, number: a.together(*[(who, KEEP, (number, THESE, json.dumps([answer])))] * 2),
    r"keeps the answer (\w+) under (\S+)": lambda a, who, answer, number: a.tries(who, {"23505": "done already"}, KEEP, number, THESE, json.dumps([answer])),
    r"asks for the answer under (\S+)": answer_under,
    r"waits five days": lambda a, who: a.do(who, "UPDATE done SET at = at - interval '5 days'"),
    r"takes out the answers that are past their days": lambda a, who: a.do(who, "SELECT core_end_answers(100)"),
    r"reads the setting (\S+)(?: for (.+))?": reads,
    r"sets the setting (\S+) to (\S+)(?: for (.+))?": sets,
    r"limits (\w+)(?: in (\w+))? to (\S+) of (\S+)": lambda a, who, whom, name, value, key: sets(a, who, key, value, name, whom),
    r"installs (\w+), with a setting (\w+) of (\d+)(, a Group may have its own)?, (?:for everybody|at (\w+))": brings,
    r"takes back the setting (\S+) for (.+)": lambda a, who, key, name: sets(a, who, key, None, name),
    r"asks who set (\w+)": lambda a, who, key: a.do(who, SET_BY, key),
    r"notes an erase, and asks in the same write": notes,
    r"notes an erase, takes it back, and asks in the same write": lambda a, who: notes(a, who, "SELECT core_unmark('erase')"),
    r"asks in another write": lambda a, who: a.do(who, "SELECT core_marked('erase')", otherwise="it was not noted"),
    r"counts the notes that are left": lambda a, who: a.do(who, "SELECT count(*) FROM mark"),
}


if __name__ == "__main__":
    raise SystemExit(play(pathlib.Path(__file__).with_suffix(".txt"), VERBS, Story, up_to="nodes"))
