"""shared/stand/fixtures/dev-stand/seed.py <seed.json> · what is NOT yet a seed file.

Everything the operator lands (global and its declarations, the operator's group, Starter and Operator tools, the declared
tools, sidebar entries, the sidebar, the template index, the real templates, the stand-ins, the kit, the panel frame and the
real page frame, the fixtures) now lives as files under packages/ and is landed by the stand seed's load.py ($PKG_SEED/load.py, git -> brain).

Left here, because they are not the operator's nodes: the three dev-stand people (Ana, Ben, Cy) each create their OWN person
node with the id the stand-in identity gives them; so does the broker's identity (broker_identity: on a stand no broker runs to make it). This script also writes the seed file's names the tests read
(setup, operator_group, global, declarations, template_index, frame, tools), from the loader's deterministic ids.
Order on a fresh stand: $PKG_SEED/load.py --out results/seed.json, then this.

Then the packages that declare what brain-api serves, installed as a deployment installs them (schema step 54): since core 7.6
the server reads /panel from the declarations landed on "all" (web.shell, core_declarations()) alone, so
a stand seeded by the loader alone answers 404 on every /panel path (the loader no longer seeds the old shell:paths copy). Base and the
Shell ($PKG_PACKAGES/base, shell) and the stand's own package go in with one request, the one `python3 -m pkg install` sends, as the
operator; the Shell's release declares web.shell. A second run changes nothing and writes nothing.
"""
import json, os, sys, urllib.parse, uuid
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, ROOT)                                                             # core
sys.path.insert(0, os.path.join(ROOT, "installer"))                                   # pkg (corepath, and the installer below)
from pkg import install, read, send
from pkg.corepath import packages_root, seed_root
sys.path.insert(0, seed_root())                            # the stand seed's loader (PKG_SEED)
from core.tests.client import call, token, API
import load as seeds
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from people import STAND_BROKER, dev_people


INSTALL = ("base", "shell")   # the Shell declares web.shell (the /panel files); it uses Base
STAND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "packages")   # STAND ONLY packages (packages/1_stand): never on a real deployment


def is_stand(origin):
    """a stand is on this machine (localhost, 127.0.0.1, ::1, *.localhost, *.test) or is exactly the origin its launcher exported as
    VEXA_STAND_ORIGIN. Never vexa.ai or a host under it, whatever is exported: those are real brains."""
    host, named = (urllib.parse.urlsplit(origin).hostname or "").lower().rstrip("."), os.environ.get("VEXA_STAND_ORIGIN", "").strip()
    if host == "vexa.ai" or host.endswith(".vexa.ai"): return False
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith((".localhost", ".test")) or bool(named) and send.same_origin(origin, named)


def install_packages():
    """Base and the Shell from $PKG_PACKAGES and the stand's own package (the fixed answers a real deployment's broker gives, GET
    /api/connections), in one request as the operator. Refused -> the seed fails: a stand with no web.shell serves no /panel.
    An API that is no stand is refused before any call: the stand's own package would give a real brain false answers."""
    if not is_stand(API): raise SystemExit("seed: %s is not a stand (its launcher names one in VEXA_STAND_ORIGIN)" % API)
    brain = send.HttpBrain(API, token=token(seeds.OP))
    try:
        changes = install.changes_for("install", [*INSTALL, "stand"], brain, [packages_root(), STAND])
        looked = send.look(brain, changes)
        if looked.in_the_way: raise SystemExit("seed: package install failed: %s" % json.dumps(looked.in_the_way))
        if looked.changes or looked.access or looked.marked: send.write(brain, changes, looked.digest)
    except (read.Refused, send.Refused, send.NoAnswer) as e: raise SystemExit("seed: package install failed: %s" % e)
    print("packages installed as production installs them:", ", ".join("%s %s" % (one.package, one.version) for one in changes))


def broker_identity():
    """the broker's own identity node, at the id the brain names as its broker (GET /v1/setting?key=broker_identity), the one pkg
    grants `see` to for a seed holder "@broker"; a stand whose start names none is given people.py's, by the operator. On a
    deployment the running broker made it itself; a stand runs no broker, so without it every install that grants @broker is refused
    404 (the holder of the see link does not exist). Made here as itself, holding nothing, as shared/deploy/proofs/test/brokerconn_stand_test.py
    makes its own. STAND ONLY: shared/stand/fixtures/dev-stand never runs on a real deployment. A second run answers 409 and changes nothing."""
    st, b = call("GET", "/v1/setting?key=broker_identity", tok=token(seeds.OP))
    if st != 200: raise SystemExit("seed: the brain does not say which broker it runs with: %s %s" % (st, b))
    named = b["value"]; broker = named or STAND_BROKER
    st, b = call("POST", "/v1/node", {"id": broker, "body": {"kind": "Person", "name": "stand broker"}}, tok=token(broker))
    if st not in (201, 409): raise SystemExit("seed: broker identity failed: %s %s" % (st, b))
    if named is None:
        st, b = call("POST", "/v1/setting", {"key": "broker_identity", "value": broker}, tok=token(seeds.OP))
        if st != 200: raise SystemExit("seed: naming the stand's broker failed: %s %s" % (st, b))
    return broker


def main(out):
    try: S = json.load(open(out))
    except Exception: S = {}
    people = []
    for d in dev_people():                                               # stable ids on this dev stand (people.py)
        name, pid = d["name"], d["id"]
        st, b = call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=token(pid))
        if st not in (201, 409): raise SystemExit("seed: person %s failed: %s %s" % (name, st, b))
        people.append({"name": name, "id": pid})
    broker = broker_identity()
    k = seeds.sid
    decls = sorted(s["key"] for s in seeds.seeds() if s["key"].startswith("global:"))
    S.update({"operator": seeds.OP, "global": k("global"), "declarations": [k(x) for x in decls], "operator_group": k("operator:group"),
              "broker": broker, "setup": k("operator:setup/starter"), "template_index": k("panel:index"), "frame": k("shell:frame"), "people": people,
              "tools": {"new_note": k("operator:tool/new_note"), "file_into_global": k("operator:tool/file_into_global"),
                        "operator_setup": k("operator:setup/operator-tools"), "ops_report": k("operator:tool/ops_report")}})
    install_packages()
    for old in ("templates", "views", "nav", "panel"): S.pop(old, None)
    json.dump(S, open(out, "w"), indent=1)
    print("people:", ", ".join(p["name"] for p in people), "· seed file names written to", out)


if __name__ == "__main__":
    main(sys.argv[1])
