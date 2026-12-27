"""What a version drops counts for nothing while it is dropped, whether the package keeps one Setup (the core setting one_setup on) or
makes one for each version (off). Version 1 brings a Kind, a Gate with a limit, a tool and a declaration; versions 2 to 4 drop all four;
version 5 brings them back. After each version, on both brains: is the Kind landed and open, how many limits the Gate has filed, is the
declaration declared, is the tool in force. A record that a version left stays filed in a kept Setup; a landing must not read it."""
import json

from lib import *

C = Checks(); J = lambda o: json.dumps(o, sort_keys=True)
SEE = [{"kind": "see", "holder": ALL}]


def release(v, full):
    s = "setup:d/%d" % v; inside = [{"kind": "in", "dst_key": s}]
    recs = [{"key": s, "body": {"kind": "Setup", "name": "D", "version": v, "shape": "Setup/1"}, "grants": SEE},
            {"key": "page:d/p", "body": {"kind": "Page", "name": "p"}, "links": inside, "grants": SEE}]
    if full:
        recs += [{"key": "kind:Dk", "body": {"kind": "Kind", "name": "Dk", "shape": "Kind/2", "fields": {"n": {"type": "number"}}}, "links": inside, "grants": SEE},
                 {"key": "gate:d/g", "body": {"kind": "Gate", "shape": "Gate/1", "meter": "d.meter", "limit": 5}, "links": inside, "grants": SEE},
                 {"key": "tool:d/t", "body": {"kind": "Tool", "name": "d_note", "description": "Note", "input": {"type": "object", "properties": {}}, "steps": []},
                  "links": inside, "grants": SEE},
                 {"key": "decl:d", "body": {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": "sensor:dtest", "value": True},
                  "links": inside, "grants": SEE}]
    return [{"package": "D", "scope": "all", "version": "%d.0.0" % v, "records": recs}]


def brain(on):
    w = World("core_one_setup_drops_" + ("on" if on else "off")); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('one_setup', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (J(on),))
    op = w.person(9931, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (op,))
    seen = []
    for v, full in ((1, True), (2, False), (3, False), (4, False), (5, True)):
        rel = release(v, full); d = w.run(op, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
        if d.get("changes"): w.run(op, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), d["digest"]))
        tool = w.one("SELECT core_key_id_of(%s, 'tool:d/t')", (op,))
        seen.append({"v": w.one("SELECT version FROM landed WHERE name = 'D'"),
                     "kind": w.one("SELECT count(*) FROM landed_kind WHERE kname = 'Dk' AND NOT frozen"),
                     "limits": w.one("SELECT count(*) FROM fact WHERE body->>'meter' = 'd.meter'"),
                     "declared": w.one("SELECT count(*) FROM core_declarations() WHERE key = 'sensor:dtest'"),
                     "tool": w.one("SELECT EXISTS (SELECT 1 FROM node WHERE id = %s) AND NOT EXISTS (SELECT 1 FROM node_end WHERE node = %s)", (tool, tool))})
    return seen


off, on = brain(False), brain(True)
for i, (a, b) in enumerate(zip(off, on)):
    full = i in (0, 4)
    C.add("version %d: the Kind, the Gate's limit, the declaration and the tool %s, on as off" % (i + 1, "count" if full else "count for nothing"),
          a == b and a["v"] == i + 1 and (a["kind"], a["declared"], a["tool"]) == ((1, 1, True) if full else (0, 0, False))
          and a["limits"] == (1 if i < 4 else 2), (a, b))
finish("one_setup_drops", C, "what a version drops counts for nothing while it is dropped, on and off")
