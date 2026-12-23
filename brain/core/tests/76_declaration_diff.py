"""rollout step 3 (deploy/rollout/declaration-diff.py) on a stand: a brain with a LIVE web:host record (the step-53 code serves that
host) and no web.host declaration makes the diff fail; a setup that declares the host with the same paths -> ids makes it pass; a
declaration whose paths differ fails again; an ended web:host record is not counted. The diff runs read only as core_app, as the API does."""
import contextlib, importlib.util, io, json, os
from lib import *
from harness import dsn

J = json.dumps
su, app = fresh_db("core_decl_diff"); w = World("core_decl_diff", su, app); C = Checks()
OP = w.person(9811, J({"kind": "Person", "name": "operator"}))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
spec = importlib.util.spec_from_file_location("decldiff", os.path.join(REPO, "shared", "deploy", "rollout", "declaration-diff.py"))
D = importlib.util.module_from_spec(spec); spec.loader.exec_module(D)
DSN = dsn("core_decl_diff", "core_app", APP_PW)


def diff():
    o = io.StringIO()
    with contextlib.redirect_stdout(o): rc = D.main(DSN)
    return rc, o.getvalue()


def mk(body): return w.run(OP, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
PAGE = mk({"kind": "Page", "name": "home", "content": "<p>hi"})
MAP = mk({"kind": "PathMap", "content": J({"/": PAGE})})
HOST = w.run(OP, "SELECT id::text FROM core_node_key('web:host:next.example.com', %s)", (J({"kind": "WebHost", "owner": OP, "paths": MAP}),))[0][0]
rc, o = diff()
C.add("a live web:host record and no web.host declaration: the diff fails (stop before step 4)", rc == 1 and ("web:host record " + HOST) in o, o[-400:])


def setup(name, version, paths):
    s = mk({"kind": "Setup", "name": name, "version": version, "holds": [PAGE]})
    w.link(OP, mk({"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": "web.host:next.example.com", "value": {"paths": paths}}), s, IN)
    w.act(OP, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (ALL, s))
    return s
setup("Site", 1, {"/": PAGE, "/x": PAGE})
rc, o = diff()
C.add("a declaration whose paths differ from the record's map fails", rc == 1 and "paths differ" in o and "/x" in o, o[-400:])
setup("Site", 2, {"/": PAGE})
rc, o = diff()
C.add("the same paths -> ids declared: the diff passes", rc == 0 and "ok web.host:next.example.com" in o, o[-400:])
w.run(OP, "SELECT core_end(%s, 'person')", (HOST,))
rc, o = diff()
C.add("an ended web:host record is not counted", rc == 0 and HOST not in o, o[-400:])

su.close(); app.close()
finish("76_declaration_diff", C, "declaration-diff: every live web:host record needs a web.host declaration with the same paths; ended ones do not count",
       {}, "core/sql at step 54; deploy/rollout/declaration-diff.py as core_app, read only")
