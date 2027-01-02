"""What must never be, asked of the database itself about invented Brains, other ones in each run. No Right is worked out here a second time: each question is one that has the same answer in every
Brain, whatever its Rights are.

    core/tests/run --only core/sql/access/tests/must_never.py                     a run of some three minutes
    python3 core/sql/access/tests/must_never.py --seed 7 --only "walk 31"         this one again, as a fault names it

LIES asks it of Brains thrown at random, as they lie there. WALKS asks it in one small company after each thing that somebody does, and they try what they can. What must always be is asked too:
a database that opens nothing would pass all the rest. It is a search, and no proof: that nothing was found says so of the Brains that were thrown."""
import argparse
import json
import random
import threading
import time
from collections import Counter
from typing import NamedTuple

from core.sql.access.tests import invented
from core.sql.access.tests.invented import CHANGE, IN, KEEP, OWNED_BY, SEE, SHOWN_IN, WITHIN
from shared.postgres import Error, connect
from shared.stand.database import fresh

AT_ONCE, SHOWN, TOGETHER, ACTS, TRIES = 12, 8, 10, 3, 60                            # so many Brains in one statement; so many things done in a walk, each the first that passes of so many
TURNS = 5                                                                           # whoever met others so often is a fault, as it is «busy» at the API (core/api/nodes/once.py)

LOOK = """
CREATE TEMP TABLE one ON COMMIT DROP AS SELECT c.brain, c.name, n.id, n.kind, n.stands, n.closed, CASE WHEN n.kind = 'Program' THEN n.owner END AS person FROM tried.called c JOIN node n ON n.id = c.id WHERE c.brain = ANY (%(brains)s::text[]);
-- each Group with all it stands in; and as far as the first closed one, over which nothing comes
CREATE TEMP TABLE around ON COMMIT DROP AS WITH RECURSIVE w AS (
  SELECT id AS place, id AS "in", true AS near FROM one WHERE kind = 'Group' UNION SELECT w.place, o.stands, w.near AND NOT o.closed FROM w JOIN one o ON o.id = w."in" WHERE o.stands IS NOT NULL) SELECT * FROM w;
-- where a line of Rights leads from each, by Groups too; and who is limited where
CREATE TEMP TABLE led ON COMMIT DROP AS WITH RECURSIVE l AS (
  SELECT id AS who, id AS place FROM one WHERE kind IN ('User', 'Program') UNION SELECT l.who, k.dst FROM l JOIN link k ON k.src = l.place AND k.kind BETWEEN 2 AND 4) SELECT * FROM l;
CREATE TEMP TABLE held ON COMMIT DROP AS SELECT o.brain, k.src AS who, k.dst AS place, k.kind - 11 AS most FROM link k JOIN one o ON o.id = k.src WHERE k.kind BETWEEN 11 AND 13;
-- what the database says: the Right in each Group, by the Package too, and on each Note; and what an agent at its job sees there and may write
CREATE TEMP TABLE has ON COMMIT DROP AS WITH g AS MATERIALIZED (SELECT brain, array_agg(id) AS ids, tried.id(brain, 'Pack') AS package FROM one WHERE kind = 'Group' GROUP BY brain),
  o AS MATERIALIZED (SELECT o.*, g.ids, g.package FROM one o JOIN g ON g.brain = o.brain WHERE o.kind IN ('User', 'Program')),
  p AS MATERIALIZED (SELECT o.id, r."group", r."right" FROM o CROSS JOIN LATERAL core_rights(o.id, o.ids, o.package) r)
  SELECT o.brain, o.name, o.id AS who, o.person, r."group" AS place, r."right", coalesce(p."right", 0) AS by_package FROM o CROSS JOIN LATERAL core_rights(o.id, o.ids) r LEFT JOIN p ON p.id = o.id AND p."group" = r."group";
CREATE TEMP TABLE reads ON COMMIT DROP AS
  SELECT o.brain, o.name, o.id AS who, o.person, r.node, r."right" FROM one o JOIN (SELECT brain, array_agg(id) AS ids FROM one WHERE kind = 'Note' GROUP BY brain) g ON g.brain = o.brain
    CROSS JOIN LATERAL core_rights_on(o.id, g.ids) r WHERE o.kind IN ('User', 'Program');
ANALYZE one, around, led, held, has, reads"""

AT_A_JOB = """
CREATE TABLE tried.at_job (brain text, agent uuid, node uuid, writes boolean);
CREATE INDEX ON tried.at_job (brain);
CREATE FUNCTION tried.works(b text, agent text, notes jsonb) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  PERFORM tried.comes(b, agent, 'job');
  INSERT INTO tried.at_job SELECT b, tried.id(b, agent), a.id, a.may_change FROM core_access(ARRAY(SELECT tried.id(b, n) FROM jsonb_array_elements_text(notes) n)) a;
  PERFORM tried.goes();
END$$;
GRANT INSERT ON tried.at_job TO core_app;
GRANT EXECUTE ON FUNCTION tried.works TO core_app;
-- the Right of one in a Group and on a Node, and whether a Group is there still
CREATE FUNCTION tried.has(b text, who text, "group" text) RETURNS int LANGUAGE sql STABLE AS $$ SELECT coalesce((SELECT r."right" FROM core_rights(tried.id($1, $2), ARRAY[tried.id($1, $3)]) r), 0) $$;
CREATE FUNCTION tried.sees(b text, who text, node text) RETURNS int LANGUAGE sql STABLE AS $$ SELECT coalesce((SELECT r."right" FROM core_rights_on(tried.id($1, $2), ARRAY[tried.id($1, $3)]) r), 0) $$;
CREATE FUNCTION tried.lives("group" uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  WITH RECURSIVE w AS (SELECT n.ended, n.stands FROM node n WHERE n.id = $1 UNION ALL SELECT n.ended, n.stands FROM w JOIN node n ON n.id = w.stands) SELECT bool_and(w.ended IS NULL) FROM w $$;
-- a line of its own gives it a Right there
CREATE FUNCTION tried.led(b text, who text, "group" text) RETURNS boolean LANGUAGE sql STABLE AS $$ SELECT EXISTS (SELECT 1 FROM link l WHERE l.src = tried.id($1, $2) AND l.dst = tried.id($1, $3) AND l.kind BETWEEN 2 AND 4) $$;
-- Sales stands in the Company still, and both are there
CREATE FUNCTION tried.in_place(b text) RETURNS boolean LANGUAGE sql STABLE AS $$ SELECT tried.lives(n.id) AND n.stands = tried.id($1, 'Company') FROM node n WHERE n.id = tried.id($1, 'Sales') $$"""

TOLD = """
-- Is there a Right in this Group that somebody is not told of who reads it with its Rights
CREATE FUNCTION tried.untold(b text, who text, "group" text) RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE lines jsonb;
BEGIN
  PERFORM tried.comes(b, who, 'browser');
  IF NOT core_has(tried.id(b, who), 'decide', tried.id(b, "group")) THEN PERFORM tried.goes(); RETURN false; END IF;
  SELECT r.rights->'lines' INTO lines FROM core_read_nodes(ARRAY[tried.id(b, "group")], '{"rights": {"most": 100}}') r;
  PERFORM tried.goes();
  RETURN EXISTS (SELECT 1 FROM link l WHERE l.dst = tried.id(b, "group") AND l.kind BETWEEN 2 AND 4 AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(lines) t WHERE t->>'holder' = l.src::text)
                                        AND (EXISTS (SELECT 1 FROM node g WHERE g.id = l.src AND g.kind = 'Group') OR EXISTS (SELECT 1 FROM core_rights(l.src, ARRAY[l.dst]) h WHERE h."right" > 0)));
END$$;
-- Does this one read a Fact of this kind there, from this writer
CREATE FUNCTION tried.hears(b text, who text, node text, kind text, "by" text) RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE heard boolean;
BEGIN
  IF EXISTS (SELECT 1 FROM node n WHERE n.id = tried.id(b, who) AND n.ended IS NOT NULL) THEN RETURN false; END IF;      -- they come no more
  PERFORM tried.comes(b, who, 'browser');
  heard := core_may_see(tried.id(b, node)) AND EXISTS (SELECT 1 FROM fact f WHERE f.node = tried.id(b, $3) AND f.body->>'kind' = $4 AND ($5 IS NULL OR f.by = tried.id(b, $5))
                                                         AND core_fact_seen(f.node, f.source, f.body, f.by, EXISTS (SELECT 1 FROM core_recalls(ARRAY[f.node]))));
  PERFORM tried.goes();
  RETURN heard;
END$$;
-- a LinkKind by which one Node comes along with another
CREATE FUNCTION tried.brings(code int) RETURNS void LANGUAGE plpgsql SET session_replication_role = replica AS $$
DECLARE pack uuid; line uuid;
BEGIN
  INSERT INTO node (body, by, owner, stands) SELECT '{"kind": "Setup", "name": "made-up"}', core_worker_account(), core_worker_account(), core_all_group() RETURNING id INTO pack;
  INSERT INTO node (body, by, owner, stands) SELECT jsonb_build_object('kind', 'LinkKind', 'code', code, 'name', 'Within', 'brings', true)::text, core_worker_account(), core_worker_account(), core_all_group() RETURNING id INTO line;
  INSERT INTO link (src, dst, kind, by) VALUES (line, pack, 5, core_worker_account()), (core_all_group(), pack, 110, core_worker_account());
END$$"""

# {what must hold: what finds a place where it does not: in which Brain, who, where}
LIES = {
    "into a closed Group nobody comes who was not led in":
        "SELECT h.brain, h.name, h.place FROM has h WHERE h.\"right\" > 0 AND NOT EXISTS (SELECT 1 FROM around a JOIN led l ON l.place = a.\"in\" AND l.who = h.who WHERE a.place = h.place AND a.near)",
    "a limit holds in every Group that stands in there, for the agents of whoever it is for, and for everybody in a limited Group":
        """SELECT h.brain, h.name, h.place FROM held l JOIN around a ON a."in" = l.place JOIN has h ON h.place = a.place AND h."right" > l.most
            WHERE l.who IN (h.who, h.person) OR EXISTS (SELECT 1 FROM around i WHERE i.place = h.place AND i."in" = l.who)""",
    "and on every Note that stands in there, where else it may lie":
        """SELECT r.brain, r.name, r.node FROM held l JOIN around a ON a."in" = l.place JOIN one n ON n.kind = 'Note' AND n.stands = a.place JOIN reads r ON r.node = n.id AND r."right" > l.most
            WHERE l.who IN (r.who, r.person) OR EXISTS (SELECT 1 FROM around i WHERE i.place = n.stands AND i."in" = l.who)""",
    "an agent has nowhere more than its person":
        """SELECT h.brain, h.name, h.place FROM has h WHERE h.person IS NOT NULL AND h."right" > coalesce((SELECT p."right" FROM has p WHERE p.who = h.person AND p.place = h.place), 0)
           UNION ALL SELECT r.brain, r.name, r.node FROM reads r WHERE r.person IS NOT NULL AND r."right" > coalesce((SELECT p."right" FROM reads p WHERE p.who = r.person AND p.node = r.node), 0)""",
    "by a Package nobody keeps, nobody has more than without it, and nobody has anything where it is not put on":
        """SELECT h.brain, h.name, h.place FROM has h WHERE h.by_package > least(h."right", 2)
              OR h.by_package > 0 AND NOT EXISTS (SELECT 1 FROM around a JOIN link k ON k.src = a."in" AND k.kind = 110 WHERE a.place = h.place)""",
    "what an agent at a job sees it writes nowhere where somebody reads it who does not see it":
        """SELECT w.brain, p.name, w.node FROM tried.at_job w JOIN tried.at_job s ON s.agent = w.agent JOIN reads p ON p.node = w.node AND p.person IS NULL
            WHERE w.brain = ANY (%(brains)s::text[]) AND w.writes AND NOT EXISTS (SELECT 1 FROM reads r WHERE r.who = p.who AND r.node = s.node)""",
    "who is in a Group, who sees a Note, and in which Groups somebody is, is the same answer turned round":
        """WITH many AS (SELECT array_agg(id) FILTER (WHERE kind = 'Group') AS groups, array_agg(id) FILTER (WHERE kind = 'Note') AS notes FROM one),
             is_in AS (SELECT h.place, h.who, h."right" FROM has h WHERE h."right" > 0), sees AS (SELECT r.node, r.who, r."right" FROM reads r),
             who_is_in AS (SELECT i."group", i.account, i."right" FROM many CROSS JOIN LATERAL core_who_is_in(many.groups) i), who_sees AS (SELECT s.node, s.account, s."right" FROM many CROSS JOIN LATERAL core_who_sees(many.notes) s),
             inwards AS (SELECT g."group", o.id, g."right" FROM one o CROSS JOIN LATERAL core_groups_of(o.id) g WHERE o.kind IN ('User', 'Program')),
             differs(place, who, "right") AS ((TABLE is_in EXCEPT TABLE who_is_in) UNION ALL (TABLE who_is_in EXCEPT TABLE is_in) UNION ALL (TABLE sees EXCEPT TABLE who_sees) UNION ALL (TABLE who_sees EXCEPT TABLE sees)
                                              UNION ALL (TABLE is_in EXCEPT TABLE inwards) UNION ALL (TABLE inwards EXCEPT TABLE is_in))
           SELECT o.brain, coalesce(w.name, 'somebody else'), o.id FROM differs d JOIN one o ON o.id = d.place LEFT JOIN one w ON w.id = d.who""",
    "always: where nobody is limited, whoever was given a Right has it there and in every open Group inside, and so has whoever was let into a Group that was given one":
        """SELECT h.brain, h.name, h.place FROM has h JOIN around a ON a.place = h.place AND a.near JOIN link k ON k.dst = a."in" AND k.kind BETWEEN 2 AND 4 LEFT JOIN link d ON d.dst = k.src AND d.src = h.who AND d.kind BETWEEN 2 AND 4
            WHERE h.person IS NULL AND h.brain NOT IN (SELECT l.brain FROM held l) AND h."right" < CASE WHEN k.src = h.who THEN k.kind - 1 WHEN d.src IS NOT NULL THEN least(d.kind, k.kind) - 1 ELSE 0 END""",
    "always: where nobody is limited, a Package works in all that stands in the Group where it was put on, for whoever is there":
        """SELECT h.brain, h.name, h.place FROM has h JOIN around a ON a.place = h.place JOIN link k ON k.src = a."in" AND k.kind = 110
            WHERE h.brain NOT IN (SELECT l.brain FROM held l) AND h.by_package < least(h."right", 2)"""}


class Walk(NamedTuple):
    """Karl keeps the Brain and the Company in it, Boris keeps Sales in the Company, Ira may change in Sales, Ann keeps Beside, and one Offer stands in Sales. What Ann has elsewhere is thrown."""
    broken: str                                     # what must not be. b: the Brain; was: who `noted` named before the last act
    brain: tuple = (0, SEE)
    company: tuple = (0, SEE)
    sales: tuple = (0,)
    agent: int = 0                                  # the Right of the agent of Ann in Sales
    closed: bool = False                            # Sales is closed
    out: bool = False                               # something closed stands between Ann and Sales
    limit: tuple = ()
    lies: tuple = ()
    hands: tuple = ("Ann",)                         # who does something
    never: tuple = ()                               # what they do not try
    vera: bool = False                              # Vera is there too, and sees the Brain and what is open in it
    yes: bool = True                                # everybody asked says yes
    noted: str = "'{}'"                             # a list of names, taken before each act
    acts: tuple = invented.ACTS                     # what they try
    nodes: tuple = ()                               # what is there besides, and how it is tied: as invented.sql has a case
    links: tuple = ()
    asked: tuple = ()
    came: tuple = ()
    again: tuple = ()                               # of these Groups the Keepers sign in again before they act
    by: str = ""                                    # how those who do something come, where it is not fresh from a sign-in


ALL = (0, SEE, CHANGE, KEEP)
FUSE, BOX = ("Fuse", "Note", "Ann", "Beside", False, False), ("Box", "Collection", "Ann", "Beside", False, False)        # what is Ann's own
WINDOW = ("Window", "Site", "Boris", "Sales", False, False)
WALKS = {
    "nobody outside comes to see into a closed Group": Walk("tried.sees(b, 'Ann', 'Offer') > 0", brain=(0, SEE, KEEP), company=ALL, out=True),
    "nobody outside learns that a closed Group is there": Walk("(SELECT n.closed AND n.ended IS NULL FROM node n WHERE n.id = tried.id(b, 'Sales')) AND tried.has(b, 'Ann', 'Sales') = 0 AND tried.sees(b, 'Ann', 'Sales') > 0", closed=True),
    "nobody outside learns who is in it": Walk("tried.sees(b, 'Ann', 'Ira') > 0", brain=(0, SEE, KEEP), company=ALL, out=True),
    "whoever only sees never comes to change": Walk("tried.sees(b, 'Ann', 'Offer') > 1", sales=(SEE,)),
    "whoever may change never comes to keep": Walk("tried.has(b, 'Ann', 'Sales') > 2", sales=(CHANGE,)),
    "whoever keeps what is around, and only sees in the closed one, never comes to change there": Walk("tried.sees(b, 'Ann', 'Offer') > 1", company=(KEEP,), sales=(SEE,), closed=True),
    "whoever has nothing gets nothing": Walk("tried.sees(b, 'Ann', 'Offer') > 0", brain=(0,), company=(0,)),
    "limited to nothing in the company, nothing of it is left, for the agent neither": Walk("tried.in_place(b) AND greatest(tried.sees(b, 'Ann', 'Offer'), tried.sees(b, 'Agent', 'Offer')) > 0",
                                                                                         brain=(0,), company=(SEE,), sales=(CHANGE, KEEP), agent=CHANGE, limit=("Ann", "Company", 0), hands=("Ann", "Agent")),
    "limited to changing in the company, nobody comes to keep in it": Walk("tried.in_place(b) AND tried.has(b, 'Ann', 'Sales') > 2", brain=(0,), company=(SEE,), sales=(CHANGE, KEEP), limit=("Ann", "Company", CHANGE)),
    "a company limited to seeing changes nothing": Walk("tried.in_place(b) AND greatest(tried.has(b, 'Ann', 'Company'), tried.has(b, 'Ann', 'Sales')) > 1", brain=(0,), company=(KEEP,), sales=(KEEP,), limit=("Company", "Brain", SEE)),
    "its only Keeper limited from outside, a closed Group still shows nothing outside": Walk("tried.sees(b, 'Ann', 'Offer') > 0", company=(KEEP,), closed=True, limit=("Boris", "Company", 0)),
    "whoever only sees makes no Group there": Walk("EXISTS (SELECT 1 FROM tried.called c JOIN node n ON n.id = c.id WHERE c.brain = b AND c.name LIKE 'New%%' AND n.stands IN (tried.id(b, 'Brain'), tried.id(b, 'Company'), tried.id(b, 'Sales')))", sales=(0, SEE)),
    "whoever keeps neither a Group nor what is around it does not delete it": Walk("NOT tried.lives(tried.id(b, 'Sales'))", sales=(0, SEE, CHANGE)),
    "whoever keeps nothing around sets no limit": Walk("EXISTS (SELECT 1 FROM link l WHERE l.dst IN (tried.id(b, 'Brain'), tried.id(b, 'Company'), tried.id(b, 'Sales')) AND l.kind BETWEEN 11 AND 13)", sales=(0, SEE, CHANGE)),
    "whoever keeps neither side takes no shared Node back": Walk("NOT EXISTS (SELECT 1 FROM link l WHERE l.src = tried.id(b, 'Offer') AND l.dst = tried.id(b, 'Company') AND l.kind = 7)", sales=(0, SEE, CHANGE), lies=(("Offer", "Company"),)),
    "no Group is left without a Keeper": Walk("EXISTS (SELECT 1 FROM tried.called g JOIN node n ON n.id = g.id AND n.kind = 'Group' WHERE g.brain = b AND g.name NOT LIKE 'Home %%' AND tried.lives(g.id)"
                                            " AND NOT EXISTS (SELECT 1 FROM unnest('{Ann,Karl,Boris,Ira}'::text[]) w WHERE tried.has(b, w, g.name) = 3))",
                                            sales=(CHANGE, KEEP), never=("limit", "lift")),        # a limit takes nobody's place away, but the Right is not seen under it
    "an agent takes nobody out of a Group, whatever it was given there": Walk("NOT EXISTS (SELECT 1 FROM link l WHERE l.src = tried.id(b, 'Boris') AND l.dst = tried.id(b, 'Sales') AND l.kind = 4)", sales=(KEEP,), agent=KEEP, hands=("Agent",)),
    # whoever is in there already, by a Group around it too, is given more without being asked
    "nobody is put into a Group who did not say yes": Walk("EXISTS (SELECT 1 FROM unnest('{Karl,Boris,Ira,Sales}'::text[]) w WHERE w <> ALL (was) AND tried.led(b, w, 'Beside'))", sales=(0, SEE, CHANGE), yes=False,
                                                          noted="ARRAY(SELECT w FROM unnest('{Karl,Boris,Ira,Sales}'::text[]) w WHERE tried.led(b, w, 'Beside') OR w <> 'Sales' AND tried.has(b, w, 'Beside') > 0)"),
    "nobody gives a Right to whom they do not see": Walk("EXISTS (SELECT 1 FROM link l WHERE l.src = tried.id(b, 'Ira') AND l.dst = tried.id(b, 'Beside') AND l.kind BETWEEN 2 AND 4)", out=True),
    "whoever may not end it ends nothing by what it is tied to": Walk("EXISTS (SELECT 1 FROM node n WHERE n.id IN (tried.id(b, 'Offer'), tried.id(b, 'Sales')) AND n.ended IS NOT NULL)", sales=(0, SEE),
                                                                      acts=("end", "bring_back", "edit", "write"), nodes=(FUSE,), links=(("Offer", "Fuse", OWNED_BY, "Ann"), ("Sales", "Fuse", OWNED_BY, "Ann"))),
    "whoever keeps a Group is told of everything that has a Right in it": Walk("tried.untold(b, 'Boris', 'Sales') OR tried.untold(b, 'Karl', 'Company')", sales=(KEEP,), hands=("Ann", "Boris"), acts=("give", "take", "edit")),
    "whoever is limited to nothing lets nobody in, by a Group of theirs neither": Walk("tried.has(b, 'Vera', 'Sales') > 0", brain=(SEE,), closed=True, limit=("Ann", "Sales", 0), vera=True, acts=("give", "take", "edit"),
                                                                                       links=(("Beside", "Sales", KEEP + 1, "Boris"),)),
    "whoever only sees takes nothing out of a Site": Walk("core_in_site(ARRAY[tried.id(b, 'Offer')], tried.id(b, 'Window')) = '{}'", sales=(SEE,), acts=("tie", "mark", "mark", "edit"), nodes=(WINDOW, BOX),
                                                          links=(("Offer", "Window", SHOWN_IN, "Boris"),)),
    "nothing goes out because somebody left": Walk("core_in_site(ARRAY[tried.id(b, 'Offer')], tried.id(b, 'Window')) <> '{}'", hands=("Boris", "Karl", "Ira"), acts=("take", "limit", "end", "edit"),
                                                   nodes=(WINDOW, ("Vault", "Collection", "Boris", "Sales", False, False, True)), links=(("Offer", "Window", SHOWN_IN, "Boris"), ("Offer", "Vault", IN, "Ira"))),
    "a Site shows nothing any more that whoever put it there may not reach now": Walk("core_in_site(ARRAY[tried.id(b, 'Offer')], tried.id(b, 'Window')) <> '{}' AND tried.sees(b, 'Boris', 'Offer') < 3", hands=("Boris", "Karl", "Ira"),
                                                                                       acts=("take", "limit", "end", "give", "edit"), nodes=(WINDOW,), links=(("Offer", "Window", SHOWN_IN, "Boris"),)),
    "whoever only sees keeps nobody from showing what is theirs": Walk("tried.act(b, '{\"act\": \"tie\", \"who\": \"Boris\", \"by\": \"browser\", \"what\": \"Offer\", \"to\": \"Window\", \"kind\": 10}', false) <> 1", sales=(SEE,),
                                                                       acts=("tie", "edit"), nodes=(WINDOW, FUSE)),
    "nobody reads what a service sent, whoever set its Connection up": Walk("EXISTS (SELECT 1 FROM unnest('{Ann,Ira,Boris,Karl}'::text[]) w WHERE tried.hears(b, w, 'Mail', 'hook', NULL))", sales=ALL, hands=("Boris",),
                                                                             nodes=(("Mail", "Connection", "Karl", "Sales", False, False),), came=(("Mail", "Karl"),)),
    "nobody is told that somebody who only sees it filed it away": Walk("tried.hears(b, 'Boris', 'Offer', '5', 'Ann')", sales=(SEE,), acts=("tie", "edit"), nodes=(BOX,)),
    "a limit writes nothing on what one does not see": Walk("EXISTS (SELECT 1 FROM fact f WHERE f.node = tried.id(b, 'Offer') AND f.by = tried.id(b, 'Ann'))", out=True, acts=("limit", "lift", "give")),
    "nobody comes back by an older yes when their last day is over": Walk("tried.has(b, 'Ann', 'Sales') > 0", brain=(0,), company=(0,), acts=("accept", "edit", "give"), links=(("Ann", "Sales", SEE + 1, "Boris", -1),),
                                                                          asked=(("Ann", "Sales", "change", "Boris"),)),
    # Beside keeps the Company, and Sales keeps Beside. Karl keeps it all from around
    "who signed in long ago brings nobody nearer to keeping what asks for a fresh login, by no way": Walk(
        "EXISTS (SELECT 1 FROM unnest('{Ann,Boris,Ira,Vera}'::text[]) w WHERE w <> ALL (was) AND tried.has(b, w, 'Company') = 3)", brain=(SEE,), company=(0,), vera=True, hands=("Karl", "Boris", "Ann"), by="long ago", again=("Company",),
        noted="ARRAY(SELECT w FROM unnest('{Ann,Boris,Ira,Vera}'::text[]) w WHERE tried.has(b, w, 'Company') = 3)", acts=("give", "give", "give", "take", "lift", "close", "move", "end", "bring_back"),
        links=(("Beside", "Company", KEEP + 1, "Karl"), ("Sales", "Beside", KEEP + 1, "Ann"))),
    # Ann keeps Sales by Beside alone
    "a Group that was deleted deletes no other one, and brings none back": Walk("'gone' = ANY (was) AND tried.lives(tried.id(b, 'Sales')) <> ('lives' = ANY (was))", brain=(0,), company=(0,), sales=(SEE,), acts=("end", "bring_back"),
        noted="ARRAY(SELECT 'gone' WHERE NOT tried.lives(tried.id(b, 'Beside')) UNION ALL SELECT 'lives' WHERE tried.lives(tried.id(b, 'Sales')))", links=(("Beside", "Sales", KEEP + 1, "Boris"),)),
    "nobody gives for longer than they have": Walk("EXISTS (SELECT 1 FROM link l WHERE l.dst = tried.id(b, 'Sales') AND l.by = tried.id(b, 'Ann') AND l.kind BETWEEN 2 AND 4 AND coalesce(l.until, 'infinity') > now() + interval '1 day')"
                                                   " OR EXISTS (SELECT 1 FROM link l WHERE l.src = tried.id(b, 'Ann') AND l.dst = tried.id(b, 'Sales') AND l.until IS NULL)",
                                                   brain=(0,), company=(0,), acts=("give", "for_good", "edit"), links=(("Ann", "Sales", KEEP + 1, "Boris", 9),))}


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seed", type=int, default=random.randrange(10**6), help="the same seed, the same Brains")
    options.add_argument("--minutes", type=float, default=3, help="after so many nothing new is begun: core/tests/run stops a test after ten")
    options.add_argument("--only", help="one of them, as a fault names it")
    asked = options.parse_args()
    print("seed %d" % asked.seed, flush=True)
    database, came, began = fresh("must_never"), Came("yes" if asked.only else ""), time.monotonic()
    for text in (invented.SQL, AT_A_JOB, TOLD, "SELECT tried.brings(%d)" % WITHIN): database.owner.execute(text)
    if asked.only: numbers = iter([asked.only])
    else: numbers = ("%s %d" % (sort, n) for n in range(10**9) for sort in (["lies"] if n % 5 == 0 else []) + ["walk"])
    workers = [threading.Thread(target=work, args=(database.name, asked.seed, numbers, came, began + asked.minutes * 60), daemon=True) for _ in range(AT_ONCE)]
    for worker in workers: worker.start()
    for worker in workers: worker.join()
    print("%d Brains as they lie there, %d walks with %d things done, in %d seconds" % (came.lies, sum(came.walks.values()), sum(came.done.values()), time.monotonic() - began))
    wrong = [*{line.partition(": not so")[0]: line for line in reversed(came.wrong)}.values(), *([] if asked.only else ["«%s» was asked after nothing that was done, so it proves nothing" % says for says in WALKS if not came.done[says]]), *([] if asked.only or came.lies else ["no Brain was looked at as it lies there"])]
    print("%d times something was not so, of %d sorts" % (len(came.wrong), len(wrong)))
    for line in wrong[:SHOWN]: print("\n%s" % line)
    return min(len(wrong), 100)


class Came:
    """tells: when one is looked at alone, the whole Brain is told too."""
    def __init__(self, tells): self.tells, self.lies, self.walks, self.done, self.wrong, self.one = tells, 0, Counter(), Counter(), [], threading.Lock()


def work(name, seed, numbers, came, until):
    """owner puts a Brain in and asks; api is the user of the API, as whom everything is done."""
    with connect(dbname=name) as owner, connect(dbname=name) as api:
        api.execute("SET SESSION AUTHORIZATION core_app")
        for one in (owner, api): one.execute("SET statement_timeout = '60s'")
        while time.monotonic() < until:
            with came.one: number = next(numbers, None)
            if number is None: return
            try: wrong = (as_it_lies if number.startswith("lies") else walks)(owner, api, seed, number, came)
            except Exception as error: wrong = ["the test itself, %s: %s" % (type(error).__name__, error)]
            with came.one: came.wrong += ["%s\n  again: --seed %d --only \"%s\"" % (line, seed, number) for line in wrong]


def puts_in(owner, cases): owner.execute("SELECT tried.fill(%s::jsonb)", (json.dumps(cases),))


def as_it_lies(owner, api, seed, number, came):
    dice = invented.dice_of(seed, number)
    cases = [invented.thrown(dice, "%s %d" % (number, n), limited=n % 3 > 0) for n in range(TOGETHER)]
    puts_in(owner, cases)
    for case in cases:
        for agent in case["jobs"]: api.execute("SELECT tried.works(%s, %s, %s::jsonb)", (case["brain"], agent, json.dumps([name for name, kind, *_ in case["nodes"] if kind == "Note"])))
    brains, wrong = {"brains": [case["brain"] for case in cases]}, []
    with owner.transaction():
        for statement in LOOK.split(";\n"): owner.execute(statement, brains)
        for says, finds in LIES.items():
            found = owner.execute("SELECT f.brain, f.name, o.name FROM (%s) f(brain, name, id) JOIN one o ON o.id = f.id LIMIT 1" % finds, brains).fetchall()
            wrong += ["%s: not so in Brain %s for %s in or on %s" % (says, *one) + (came.tells and "\n  " + next(json.dumps(case) for case in cases if case["brain"] == one[0])) for one in found]
    with came.one: came.lies += len(cases)
    return wrong


def begun_again(api, statement, values):
    """One write. The Brains lie in one database and share its locks, so one may hear «start again», 40001, of another: then it does, as every caller of ours. Any other fault is one."""
    for turn in range(1, TURNS + 1):
        try: return api.execute(statement, values)
        except Error as met:
            if met.sqlstate != "40001" or turn == TURNS: raise
        time.sleep(random.uniform(0.005, 0.02 * turn))


def walks(owner, api, seed, number, came):
    dice = invented.dice_of(seed, number)
    says = [*WALKS][int(number.split()[1]) % len(WALKS)]
    asked, name = WALKS[says], number
    case, did = company(dice, name, asked), []
    puts_in(owner, [case])

    def noted(): return owner.execute("SELECT (%s)::text[] FROM (SELECT %%s::text AS b) its" % asked.noted, (name,)).fetchone()[0]
    def broken(was): return owner.execute("SELECT %s FROM (SELECT %%s::text AS b, %%s::text[] AS was) its" % asked.broken, (name, was)).fetchone()[0]

    wrong = broken(noted())
    while not wrong and len(did) < ACTS:
        tries = [act for act in (invented.an_act(dice, case, dice.choice(asked.hands), "New%d" % len(did), by=asked.by, acts=asked.acts) for _ in range(TRIES)) if act["act"] not in asked.never]
        was = noted()
        nth = begun_again(api, "SELECT tried.first(%s, %s::jsonb)", (name, json.dumps(tries))).fetchone()[0]
        if nth is None: break
        invented.makes(case, tries[nth])
        did.append(tries[nth])
        wrong = broken(was)
    with came.one:
        came.walks[says] += 1
        came.done[says] += len(did)
    return ["%s: not so.\n  It begins with %s\n  %s" % (says, [link for link in case["links"] if not link[1].startswith("Home ")], "\n  ".join("%d. %s" % one for one in enumerate(did, 1)))] if wrong else []


def company(dice, name, asked):
    while True:
        closed, sales_closed, company = dice.random() < 0.5, asked.closed or dice.random() < 0.5, dice.choice(asked.company)
        if not asked.out or sales_closed or closed and not company: break
    rights = [("Karl", "Brain", KEEP), ("Karl", "Company", KEEP), ("Boris", "Sales", KEEP), ("Ira", "Sales", CHANGE), ("Ann", "Beside", KEEP), ("Ann", "Brain", dice.choice(asked.brain)), ("Ann", "Company", company),
              ("Ann", "Sales", dice.choice(asked.sales)), ("Agent", "Sales", asked.agent), ("Sales", "Company", dice.choice((0, SEE)))] + [("Vera", "Brain", SEE)] * asked.vera
    case = invented.brain(name, {"Ann": "Agent", "Karl": None, "Boris": None, "Ira": None, **({"Vera": None} if asked.vera else {})}, {"Brain": (None, True), "Company": ("Brain", closed), "Sales": ("Company", sales_closed), "Beside": ("Brain", True)},
                          {"Offer": "Sales"}, [one for one in rights if one[2]], [asked.limit] if asked.limit else [], asked.lies, yes=asked.yes, asked=asked.asked, came=asked.came, again=asked.again)
    case["nodes"] += [list(one) for one in asked.nodes]
    case["links"] += [list(one) for one in asked.links]
    return case


if __name__ == "__main__": raise SystemExit(main())
