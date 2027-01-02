"""Does each check still see what it is there for?   The tree is copied, faults are put into the copy, and the check must name each of them.

A check that has gone blind says the same as one that found nothing. So for every sort of fault a check looks for, one made-up fault stands here, and a
check without any is a failure too. What a check said of the copy before the faults were put in counts for nothing, so a tree that is half done does no harm."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CHECKS = "shared/checks"
SECONDS = 300
TRIED_ELSEWHERE = {"check": "it only starts the others"}


def more(text): return lambda was: was + text                                              # at the end. A file that is not there is made
def put(known, instead): return lambda was: re.sub(known, lambda _: instead, was, count=1, flags=re.M)
def begun(known, text): return lambda was: re.sub(known, lambda m: m[0] + text, was, count=1, flags=re.M)
def gone(was): return None


def said(change):
    """In a file of JSON."""
    def do(was):
        value = json.loads(was)
        change(value)
        return json.dumps(value)
    return do


PY, SQL, PAGE = "core/api/nodes/made_up.py", "core/sql/reading/changes.sql", "core/api/nodes/README.md"
CONTRACTS, API = "shared/contracts", "shared/contracts/api/"
RULES = "core/sql/access/rules.sql"
# an answer for many Nodes, put together beside core_access; and who keeps a Group, worked out beside core_who_is_in with other names for everything
ANOTHER_WAY = """
CREATE FUNCTION core_made_up_change(nodes uuid[]) RETURNS SETOF uuid LANGUAGE sql AS $$
  SELECT s.id FROM public.core_sees($1) s, public.core_needs('change') n, public.core_by_key() k WHERE least(s."right", k.at_most) >= n.here AND EXISTS (SELECT 1 FROM public.core_acts()) $$;
"""
SAME_AGAIN = """
CREATE FUNCTION core_made_up_of(places uuid[], most int) RETURNS SETOF uuid LANGUAGE sql AS $$
  SELECT z.account FROM (SELECT q.account, q."group" = places[1] AS first, array_agg(q."group") AS groups FROM public.core_could_be_in($1, $2) q GROUP BY 1, 2) z
   CROSS JOIN LATERAL public.core_rights(z.account, z.groups, lasts => 'infinity') m WHERE m."right" = 3 $$;
"""
# {the check, and what it is given: [(the file, what becomes of it, what the check says then)]}
FAULTS = {
    "examples": [
        (CONTRACTS + "/fact/golden/refused.json", said(lambda all_: all_[0].update(verdict="accept")), "fact/golden/refused.json:1 should be taken and is refused"),
        (CONTRACTS + "/jobs/README.md", gone, "jobs/README.md:1 is missing"),
        (CONTRACTS + "/made_up/made-up.schema.json", more('{"$id": "https://example.test/made-up", "$defs": {}}'), "made_up:1 is not in sides.json"),
        (CONTRACTS + "/sides.json", said(lambda of: of["contracts"]["fact"]["between"].append("core/api/keys")), "core/api/keys:1 no test there runs the examples of fact"),
        (API + "addresses.json", said(lambda of: of["addresses"].append({"site": "main", "methods": ["GET"], "path": "/v1/made-up", "who": ["anyone"], "largest": 1000, "gives": "api.schema.json#/$defs/made_up"})),
         "names the form api.schema.json#/$defs/made_up, which is not there"),
        (API + "addresses.json", more(""), "has no example of GET /v1/made-up"),
        (API + "golden/made-up.json", more('[{"title": "made up", "schema": "api.schema.json#/$defs/exchange", "verdict": "accept", "value": {"asks": {"who": "nobody", "method": "GET", "path": "/v1/nowhere"}, "answers": {"status": 200, "body": {}}}}]'),
         "says yes at an address that is not in addresses.json"),
        (CONTRACTS + "/fact/golden/written.json", said(lambda all_: all_[0].update(verdict="refuse")), "should be refused and is taken"),
        (CONTRACTS + "/fact/golden/written.json", more(""), "is refused and does not say why"),
        (CONTRACTS + "/bare/README.md", more("# bare\n"), "bare:1 has no form"),
        (CONTRACTS + "/sides.json", said(lambda of: of["contracts"].update(bare={"between": [], "double": "nowhere"})), "bare/golden:1 has no example that is taken"),
        (CONTRACTS + "/sides.json", said(lambda of: of["contracts"]["jobs"].update({"between": ["edge"], "run by the other side": ["nowhere"], "double": "edge"})), "has no example of nowhere, and a side says it runs them"),
        (CONTRACTS + "/sides.json", more(""), "jobs/golden:1 has examples of work, and no side runs them"),
        (CONTRACTS + "/sides.json", more(""), "nowhere:1 is missing: it stands in for a side of bare"),
        (CONTRACTS + "/sides.json", more(""), "edge:1 no test runs the examples of jobs on it"),
    ],
    "sealed": [
        (API + "kinds.json", more("\n"), "contracts/api:1 changed since it was marked"),
        (CONTRACTS + "/made_up/made-up.schema.json", more("{}"), "contracts/made_up:1 has no mark"),
        (CONTRACTS + "/sides.json", gone, "sides.json:1 is gone and its mark is there"),
    ],
    "made": [
        (API + "addresses.json", said(lambda of: of["addresses"].append({"site": "main", "methods": ["GET"], "path": "/v1/made-up", "who": ["anyone"], "largest": 1000})), "GET /v1/made-up is promised and nobody serves it"),
        (API + "addresses.json", said(lambda of: [one.update(largest=7) for one in of["addresses"] if one["path"] == "/v1/find"]), "/v1/find: the contract says"),
        (API + "addresses.json", said(lambda of: of["addresses"].remove(next(one for one in of["addresses"] if one["path"] == "/v1/walk"))), "/v1/walk is served and is not in"),
        ("installer/made_up.py", more('"""Made up."""\nASKED = ("POST", "/v1/nowhere"), ("DELETE", "/v1/find?at=1")\n'), "asks for POST /v1/nowhere"),
        ("installer/made_up.py", more(""), "asks for DELETE /v1/find"),
        ("../broker/vexa_broker/broker-routes.v1.json", more('{"routes": []}'), "and the Broker has no such route"),
        ("installer/made_up.py", more("WAITS = 24      # as in core/api/request/time_limit.py#WAIT_SECONDS\n"), "is not as core/api/request/time_limit.py has WAIT_SECONDS"),
        (API + "mcp.schema.json", said(lambda of: of["$defs"].update(made_up={"required": [], "properties": {}})), "made_up takes {}"),
        ("edge/every-host", begun(r"@inside path ", "/v1/nowhere "), "closes /v1/nowhere, which is no address"),
        ("edge/every-host", put(r"/v1/may-use/\* ", ""), "/v1/may-use/{id} is for the inside only"),
        ("edge/every-host", put(r"read_body \d+s", "read_body 1s"), "waits 1 seconds for a body"),
        ("edge/hosts/brain", put(r"max_size 8MiB", "max_size 1KB"), "lets 1000 bytes through, and the largest that any address takes is"),
        ("edge/hosts/confirm", put(r"max_size 8KB", "max_size 1KB"), "edge/hosts/confirm:1 lets 1000 bytes through to"),
        ("edge/hosts/confirm", put(r" /v1/confirm ", " /v1/nowhere "), "does not let /v1/confirm through"),
        ("edge/hosts/confirm", more("# core:9999\n"), "lets /v1/nowhere through, which is no address"),
        ("edge/hosts/confirm", more(""), "asks the API at 9999, where it does not listen"),
        ("core/sql/create/api-may-call.sql", more("GRANT EXECUTE ON FUNCTION core_nowhere TO core_app;\nGRANT DELETE ON node TO core_app;\n"), "lets the API call core_nowhere, which the contract does not have"),
        ("core/sql/create/api-may-call.sql", more(""), "says of the table node"),
        (CONTRACTS + "/database/api_may.json", said(lambda of: of["functions"].update(core_made_up={"folder": "nodes", "refuses": ["42501"]})), "has core_made_up, which the API may not call"),
        (CONTRACTS + "/database/api_may.json", more(""), "has no refusal of core_made_up"),
        ("core/sql/reading/open.sql", put(r"links jsonb, rights jsonb\)", "rights jsonb, links jsonb)"), "core_read_nodes gives"),
        ("core/sql/access/rules.sql", put(r"CREATE FUNCTION core_may\(act text", "CREATE FUNCTION core_may(made_up text"), "core_may takes"),
        (PY, more('ASKED = "SELECT made_up FROM core_read_nodes(ids => %s, made_higher => %s)"\n'), "core_read_nodes takes"),
        (PY, more(""), "asks for made_up"),
        (API + "api.schema.json", said(lambda of: of["$defs"]["why"]["enum"].append("made_up")), "has made_up, and core/api/request/refusal.py does not"),
        (CONTRACTS + "/package/package.schema.json", put(r'"const": 404', '"const": 410'), "says not_found with 410"),
        ("shared/deploy/compose/docker-compose.yml", more("# BRAIN_MADE_UP\n"), "has BRAIN_MADE_UP: the API does not read it"),
        ("shared/deploy/compose/docker-compose.yml", put(r"BRAIN_LISTEN_ON", "LISTENS_ON"), "does not give BRAIN_LISTEN_ON, without which the API does not start"),
        ("shared/deploy/README.md", put(r"`BRAIN_POOL_MAX`", ""), "does not say what BRAIN_POOL_MAX is for"),
        ("core/sql/health/upkeep.sql", more("-- WHEN 'made_up' THEN RETURN\n"), "has the part made_up only"),
        ("core/sql/access/README.md", more("«This rule is made up.»\n"), "quotes «This rule is made up.»"),
        ("core/sql/access/rules.sql", begun(r"^    \('hear', .*\n", "    ('made_up', 3, 'nowhere', false),\n"), "core_has does not know the place «nowhere»"),
        ("core/sql/access/rules.sql", begun(r"^    \('site', .*\n", "    ('made_up', 1),\n"), "knows the way made_up, and core_keys"),
    ],
    "places": [
        (PY, more('"""Made up."""\nimport shared.contracts.examples\nfrom core.api.request.refusal import made_up\n'), PY + ":1 is not named in"),
        (PY, more(""), PY + ":2 imports shared.contracts.examples, and may not lean on it"),
        (PY, more(""), PY + ":3 takes made_up of core/api/request, which is no door of it"),
        ("installer/made_up.py", more('"""Made up."""\nimport shared.postgres\nimport core.api.nodes.find\n'), "installer/made_up.py:2 imports shared.postgres, and may not lean on it"),
        ("installer/made_up.py", more(""), "installer/made_up.py:3 imports core.api.nodes.find, and may not lean on it"),
        ("core/api/request/made_up.py", more('"""Made up."""\nfrom core.api.server import start\n'), "lean on each other"),
        (PAGE, begun(r"^## Doors[^\n]*\n", "\n`core_nowhere`, `request/refusal.nowhere` and `keys/sign.nowhere`\n"), "no page has  core_nowhere"),
        (PAGE, more(""), "no page has  core/api/request/refusal.nowhere"),
        ("core/sql/reading/README.md", begun(r"^## Doors[^\n]*\n", "\n`core_act_as (nothing at all)`\n"), "two pages    have core_act_as"),
        ("core/api/keys/README.md", put(r"^## Doors", "## Door"), "no doors     core/api/keys has no part ## Doors"),
        ("core/sql/tables/tables.sql", more("\nCREATE FUNCTION core_made_up() RETURNS int;\nSELECT core_made_higher();\n"), "calls core_made_higher of core/sql/reading, which stands above it"),
        (SQL, more("\nCREATE FUNCTION core_made_higher() RETURNS int;\nSELECT core_made_up();\n"), "calls core_made_up, which is no door of core/sql/tables"),
        ("core/api/made_up/one.py", more('"""Made up."""\n'), "core/api/made_up:1 has no README.md"),
        ("core/api/keys/README.md", put(r"^- \*\*Without it:\*\*", "- Without it:"), "core/api/keys/README.md:1 does not say: Without it"),
    ],
    "core-names-none": [
        (PY, more('ONE = {"kind": "MadeUp"}\n'), "asks for the Kind MadeUp"),
        (PY, more('WHERE = "packages/made_up/"\n'), "opens a folder of Packages"),
    ],
    "core-names-none --packages made": [
        ("made/umbrellas/package.py", more('class Umbrella(Node): pass\nPackage("Umbrellas")\n'), ""),
        (PY, more("# an Umbrella, and the Umbrellas\n"), "names Umbrella, declared in made/umbrellas/package.py"),
        (PY, more(""), "names Umbrellas, declared in made/umbrellas/package.py"),
    ],
    "names": [
        (PY, more('"""Made up."""\n\n\ndef nobody_calls_it(): return "SELECT core_acess(1)"\n'), "nothing in core/sql makes core_acess"),
        (PY, more(""), "nobody uses nobody_calls_it"),
        (PY, more(""), PY + ":1 nobody imports this file"),
        (SQL, more("\nCREATE FUNCTION core_nobody_calls_it() RETURNS int;\nCREATE FUNCTION core_only_let() RETURNS int;\n"), "nobody uses core_nobody_calls_it"),
        ("core/sql/create/api-may-call.sql", more("GRANT EXECUTE ON FUNCTION core_only_let() TO core_app;\n"), "the API may call core_only_let and does not"),
    ],
    "own-code-only": [
        (PY, more("import os, pickle, urllib.request\nfrom . import find\n"), "imports pickle, which is not on the list"),
        (PY, more(""), "imports by a point"),
        (PY, more('eval("1")\n'), "eval makes code while running"),
        (PY, more('os.system("true")\n'), "os.system runs or ends a program"),
        (PY, more("getattr(os, PY)\n"), "getattr with a name made while running"),
        (PY, more('urllib.request.urlopen("x")\n'), "opens a connection"),
        (PY, more('ASKED = "SELECT core_act_as(1)"\n'), "tells the database who acts"),
        ("core/api/server/start.py", put(r"os\._exit", "os.made_up"), "allows core/api/server/start.py «os._exit runs», which it does no more"),
    ],
    "one-concern": [
        (PY, more("ONE = 1\n"), PY + ":1 does not say at its top what it is for"),
        (SQL, more("\nCREATE TABLE made_up (id int);\nCREATE INDEX made_up_at ON made_up (id);\nCREATE ROLE made_up;\nGRANT SELECT ON made_up TO core_app;\nCREATE POLICY made_up ON made_up;\n"), "makes a table"),
        (SQL, more(""), "makes an index"),
        (SQL, more(""), "makes a user of the database"),
        (SQL, more(""), "makes what the API may call"),
        (SQL, more(""), "makes a wall around a table"),
        ("core/sql/tables/tables.sql", more("\nCREATE TABLE made_up (id int);\n\n-- stays: a day\nCREATE TABLE never_ends (id int);\n"), "made_up does not say how long its rows stay"),
        ("core/sql/tables/tables.sql", more(""), "nothing in core/sql ever takes a row out of never_ends"),
    ],
    "one-place-for-rights": [
        (SQL, more("\nSELECT 1 FROM public.link l WHERE l.kind > 1 AND l.kind < 5;\nSELECT max(r.\"right\") > 2 FROM made_up r;\nSELECT max(\"right\") > 2 FROM made_up;\n"), "reads «kind > 1»"),
        (SQL, more(""), 'says for itself what a Right is enough for, «"right") > 2»'),
        (SQL, more("CREATE FUNCTION core_made_up_in() RETURNS boolean AS $$ SELECT EXISTS (SELECT 1 FROM public.core_is_in(one) g WHERE g.\"group\" = here) $$;\n"), "core_made_up_in asks core_is_in and puts"),
        (SQL, more("CREATE FUNCTION core_made_up_who() RETURNS boolean AS $$ SELECT one IN (SELECT w.account FROM public.core_who_is_in(ARRAY[here]) w) $$;\n"), "core_made_up_who asks core_who_is_in and puts"),
        (SQL, more("CREATE FUNCTION core_made_up_own() RETURNS boolean AS $$ SELECT EXISTS (SELECT 1 FROM public.node n WHERE n.id = one AND n.owner = me.account) $$;\n"), "core_made_up_own asks by itself whose a Node is"),
        (SQL, more("CREATE FUNCTION core_made_up_other() RETURNS boolean AS $$ SELECT EXISTS (SELECT 1 FROM public.node n WHERE public.core_person() = n.owner) $$;\n"), "core_made_up_other asks by itself whose a Node is"),
        (SQL, more("\nCREATE FUNCTION core_made_up_key() RETURNS void AS $$ SELECT core_refuse(k.no) FROM public.core_by_key() k $$;\n"), "core_made_up_key asks core_by_key and puts an answer together by itself"),
        (SQL, more("\nCREATE FUNCTION core_made_up_since() RETURNS void AS $$ SELECT public.core_went_since(one, here, 1) $$;\n"), "core_made_up_since asks core_went_since and puts"),
        (SQL, more("\nSELECT 1 FROM public.link l WHERE l.kind = 2;\nSELECT n.stands FROM public.node n;\n"), "reads «kind = 2»"),
        (SQL, more(""), "reads «.stands»"),
        (SQL, more("SELECT CASE WHEN true THEN 'yes' END;\nCREATE FUNCTION core_decide_made_up() RETURNS int;\n"), "gives an answer of its own"),
        (SQL, more(""), "has a function that decides"),
        (SQL, more('SELECT x."right" >= 2;\nSELECT core_refuse(\'made up\');\nSELECT core_is_guest(1);\n'), "says for itself what a Right is enough for"),
        (SQL, more(""), "refuses with words of its own"),
        (SQL, more(""), "asks whether somebody is a guest"),
        (SQL, more('SELECT 1 FROM public.core_rights(one, ARRAY[here]) r WHERE r."right" >= asked;\n'), "holds a Right against another by itself"),
        (SQL, more('SELECT least(y."right", own."right") FROM made_up y, made_up own;\n'), "works out by itself which Right comes of two"),
        (SQL, more("SELECT 1 FROM public.fact f WHERE f.source = 'consent' AND public.core_has(f.by, 'decide', here);\n"), "says by itself whose yes counts"),
        (SQL, more("SELECT core_may(CASE WHEN made THEN 'give' ELSE 'take' END, here);\nSELECT CASE WHEN made THEN f.by = public.core_for_myself() END;\nSELECT one = core_for_myself() OR made;\n"), "says by itself which act it is"),
        (SQL, more("SELECT core_setting('keepers_sign_in_again', here);\nSELECT CASE WHEN made THEN core_done_for() ELSE one END;\nSELECT core_has(one, 'make', NULL, here) AND core_package_holding(here) IS NULL;\n"), "says by itself who reads a Fact"),
        (SQL, more(""), "says by itself who may ask for a list"),
        (SQL, more(""), "says by itself when a Keeper signs in again"),
        (SQL, more(""), "says by itself who keeps what is new"),
        (SQL, more(""), "says by itself where one works"),
        (SQL, more("SELECT core_comes_by('automation') = 'yes' AND EXISTS (SELECT 1 FROM core_rights(one, ARRAY[here]) r);\n"), "lays a key and a Right together by itself"),
        (RULES, more(ANOTHER_WAY), "core_made_up_change asks core_by_key and puts an answer together by itself"),
        (RULES, more(""), "core_made_up_change asks core_needs and puts"),
        (RULES, more(""), "core_made_up_change asks core_acts and puts"),
        (PY, more('RIGHTS = ("see", "change")\nKEEP = 4\nASKED = "SELECT 1 FROM link WHERE kind = 2"\n'), "has a list of its own of what a Right is, change, see"),
        (PY, more(""), "has the number of a Right of its own"),
        (PY, more(""), PY + ":3 reads «kind = 2»"),
        (PY, more("if not keeper: raise ValueError\nif one in me.groups: raise ValueError\n"), "says no because somebody is no Keeper"),
        (PY, more(""), "says no because of the Groups somebody is in"),
        (PY, more("if node.owner != me: raise Refusal(403, 'not_allowed', 'Made up.')\n"), "says no by itself, «Made up.»"),
        (SQL, more("SELECT 1 WHERE me.through NOT IN ('made', 'up');\nSELECT 1 WHERE (public.core_acting()).through = 'made';\n"), "asks for itself by which way somebody came, «through NOT IN ('made'"),
        (SQL, more(""), "asks for itself by which way somebody came, «through = 'made'"),
        (SQL, more("CREATE FUNCTION core_made_up_two() RETURNS boolean AS $$ SELECT core_has(one, 'see', here) OR core_has(other, 'decide', here) $$;\n"), " puts two answers of the rules together, core_has core_has"),
        (SQL, more("-- Decides nothing: made up.\nCREATE FUNCTION core_made_up_gathers() RETURNS boolean AS $$ SELECT core_has(one, 'decide', here) $$;\n"), "core_made_up_gathers says that it decides nothing, and is not in GATHER"),
        ("core/sql/access/joining.sql", put(r"^-- Decides nothing: it lists what the caller.*\n", ""), "core_sent is in GATHER, and no function says so of itself"),       # the words went to another one
        (SQL, more("CREATE FUNCTION core_made_up_member() RETURNS boolean AS $$ SELECT here IN (SELECT g.\"group\" FROM public.core_groups_of(one) g) $$;\n"), "core_made_up_member asks core_groups_of and puts"),
        (SQL, more("DO $$ BEGIN IF NOT public.core_has(one, 'decide', here) THEN RAISE EXCEPTION 'made up: a Keeper does it' USING ERRCODE = '23514'; END IF; END$$;\n"), "says a no of its own behind a question of the rules"),
        (SQL, more("CREATE FUNCTION core_made_up_sees() RETURNS boolean AS $$ SELECT core_may_see(one) AND EXISTS (SELECT 1 FROM core_recalls(ARRAY[two])) $$;\n"), " puts two answers of the rules together, core_may_see core_recalls"),
        (SQL, more("DO $$ DECLARE its uuid := (SELECT n.owner FROM public.node n WHERE n.id = one); BEGIN SELECT n.owner INTO its FROM public.node n; END$$;\n"), "asks by itself whose a Node is, «= (SELECT n.owner»"),
        (SQL, more("SELECT 1 FROM public.node n WHERE n.owner::text = who;\nSELECT 1 FROM public.node n WHERE who = n.owner;\n"), "asks by itself whose a Node is, «n.owner::text =»"),
        (SQL, more(""), "asks by itself whose a Node is, «= n.owner»"),
        (SQL, more("SELECT 1 FROM public.link l WHERE l.kind BETWEEN 1 AND 5;\nSELECT coalesce(max(r.\"right\"), 0) > 2 FROM made_up r;\n"), "reads «kind BETWEEN 1»"),
        (SQL, more(""), 'says for itself what a Right is enough for, «"right"), 0) > 2»'),
        (PY, more("if node['owner'] != caller.account: raise made_up()\n"), "says no because of whose it is"),
        (PY, more("if caller.through == 'machine': raise Refusal(404, 'not_found', 'Made up.')\n"), "says no because of the way somebody came"),
        (PY, more("if base.execute('SELECT core_is_guest(%s)', (one,)): raise Refusal(404, 'not_found', 'Made up.')\n"), "says no because somebody is a guest"),
        (PY, more("if not it['may_change'] or it.kind != 'made up': raise Refusal(403, 'not_allowed', 'Mixed.')\n"), "says no by itself, «Mixed.»"),
        (SQL, more("DO $$ BEGIN RAISE EXCEPTION 'made up; too' USING ERRCODE = '42501'; END$$;\n"), "says no by itself, «made up; too»"),
        (SQL, more("DO $$ BEGIN RAISE EXCEPTION 'any code' USING ERRCODE = code; END$$;\n"), "says no by itself, «any code»"),
        (SQL, more("DO $$ BEGIN RAISE insufficient_privilege USING MESSAGE = 'no format'; END$$;\n"), "says no by itself, «no format»"),
        (SQL, more("CREATE FUNCTION core_made_up_told(body jsonb, may_change boolean) RETURNS jsonb;\n"), "core_made_up_told is given «may_change boolean» and leaves something out"),
        (SQL, more("DO $$ BEGIN IF public.core_json(OLD.body)->'sum' <> public.core_json(NEW.body)->'sum' THEN NULL; END IF; END$$;\n"), "says who may change one field, «public.core_json(OLD.body)->'sum'»"),
        (SQL, more("DO $$ BEGIN IF core_stays_made_up(OLD.body) AND NOT core_stays_made_up(NEW.body) THEN NULL; END IF; END$$;\n"), "says who may change one field, «core_stays_made_up(OLD.body)»"),
        (SQL, more("SELECT 1 FROM public.fact f WHERE f.body#>>'{body,person}' = public.core_for_myself()::text;\n"), "tells by a field whom it is for"),
        (SQL, more("SELECT 1 FROM public.fact f WHERE me.account = (f.body->>'made_up')::uuid;\n"), "tells by a field whom it is for, «me.account"),
        (SQL, more("SELECT n.body->'agent_writes' FROM public.node n;\n"), "reads «agent_writes»"),
        (SQL, more("SELECT 1 FROM public.node n WHERE n.kind = 'NodeFact' AND n.body ? 'written_by';\n"), "says who alone writes one Fact"),
        (CONTRACTS + "/fact/made-up.schema.json", more('{"properties": {"agent_writes": {}}}'), "fact/made-up.schema.json:1 has the word «agent_writes»"),
        (PY, more("SAID = made.get('only_for')\n"), "has the word «only_for»"),
        ("installer/words/made_up.py", more("class NodeFact:\n    class Meta:\n        written_by = None\n"), "lets NodeFact say written_by"),
        ("../broker/vexa_broker/held/door.py", more("def made_up(person, owner):\n    if person != owner: raise gr.Refused('not_yours')\n"), "hands out a login or not by a reason that is not known here, «not_yours» in made_up"),
        ("edge/made_up.go", more('var rights = []string{"see", "change"}\n'), 'edge/made_up.go:1 has a list of its own of what a Right is: "see", "change"'),
    ],
    "worked-out-once": [
        (RULES, more(SAME_AGAIN), "core_made_up_of works out what core_who_is_in in core/sql/access/rights-read.sql does"),
        (SQL, more(SAME_AGAIN.replace("made_up_of", "made_up_elsewhere")), "core_made_up_elsewhere works out what core_who_is_in in core/sql/access/rights-read.sql does"),
        (CHECKS + "/known.json", said(lambda of: of.setdefault("worked-out-once", {}).update(made_up=1)), "knows of more than there is, «made_up»"),
    ],
    "twice": [
        (PY, more('"""Made up."""\nONE = ("umbrella", "boot", "coat")\n'), ""),
        (SQL, more("\nSELECT 1 WHERE 'coat' IN ('boot', 'coat', 'umbrella');\n"), "lists boot, coat, umbrella"),
        (PY, more('READ = ("money", "opens", "wall", "deletes", "none")\n'), "lists deletes, money, none, opens, wall"),        # a copy that says where it stands hides no other
        (PAGE, more("\n| `run_tries` | 999 |\n"), "says 999 of run_tries"),
        (PAGE, more("\nAt most 998 times, the **Setting** `run_tries`. `run_tries`, usually 997.\n"), "says 998 of run_tries"),
        (PAGE, more(""), "says 997 of run_tries"),
        (CHECKS + "/known.json", said(lambda of: of.setdefault("twice", {}).update(made_up=1)), "knows of more than there is, «made_up»"),
    ],
    "mistakes": [
        (PY, more('"""Made up."""\nimport os\nONE: int = "one"\nexec("1")\nTWO = 2  # type: ignore\n'), PY + ":1 wrong"),
        (PY, more(""), PY + ":1 types"),
        (PY, more(""), PY + ":1 dangerous"),
        (PY, more(""), PY + ":1 silenced"),
    ],
}


def copied(tree, to): return shutil.copytree(tree, to, symlinks=True, ignore=shutil.ignore_patterns("node_modules", "__pycache__", "results", ".*"))


def changed(tree, file, change):
    path = os.path.join(tree, file)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    was = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f: was = f.read()
    now = change(was)
    if now is None: os.remove(path)
    else:
        with open(path, "w", encoding="utf-8") as f: f.write(now)


def ran(tree, *words):
    done = subprocess.run([sys.executable, "-B", os.path.join(tree, CHECKS, words[0]), *words[1:]], cwd=tree, capture_output=True, text=True, timeout=SECONDS)
    return done.returncode, done.stdout + done.stderr


def not_seen(check, whole):
    """-> what this check should have named and did not; None where a tool that it needs is missing"""
    with tempfile.TemporaryDirectory() as folder:
        folder = os.path.realpath(folder)
        tree, words = copied(whole, os.path.join(folder, "brain")), check.split()
        if check == "sealed": ran(tree, check, "write")
        os.makedirs(os.path.join(tree, "made"), exist_ok=True)              # the folder of made-up Packages
        code, before = ran(tree, *words)
        if code == 3: return None
        for file, change, _ in FAULTS[check]: changed(tree, file, change)
        code, after = ran(tree, *words)
    new = [line for line in after.split("\n") if line not in before.split("\n")]
    missing = [names for _, _, names in FAULTS[check] if not any(names in line for line in new)]
    return missing + ["(it ended with %d and said: %s)" % (code, "\n".join(new)[:3000])] if missing or code != 1 else []


class OneFaultEach(unittest.TestCase):
    def test_each_check_names_what_was_put_in(self):
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor() as side_by_side:
            whole = copied(BRAIN, os.path.join(folder, "brain"))             # one and the same for all, whoever writes in the tree meanwhile
            came = dict(zip(FAULTS, side_by_side.map(lambda check: not_seen(check, whole), FAULTS)))
        for check, missing in came.items():
            with self.subTest(check):
                if missing is None: self.skipTest("its tools are not here")
                if missing: self.fail("it does not see:\n  " + "\n  ".join(missing))

    def test_no_check_is_left_out(self):
        here = {name for name in os.listdir(os.path.join(BRAIN, CHECKS)) if os.path.isfile(os.path.join(BRAIN, CHECKS, name)) and "." not in name}
        self.assertEqual(here, {check.split()[0] for check in FAULTS} | set(TRIED_ELSEWHERE))


if __name__ == "__main__": unittest.main()
