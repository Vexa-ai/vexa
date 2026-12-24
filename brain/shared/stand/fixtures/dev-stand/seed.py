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
Shell ($PKG_PACKAGES/0_base, 1_shell) go in through pkg.hot.everything (pkg install --all), the same compile, plan, batch and landing as `python3 -m pkg
install`, as the operator; the Shell's install lands web.shell. A second run plans nothing and writes nothing.
"""
import json, os, sys, uuid
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
sys.path.insert(0, os.path.join(ROOT, "installer"))                                   # pkg (corepath, and the installer below)
from pkg.corepath import packages_root, seed_root
sys.path.insert(0, seed_root())                            # the stand seed's loader (PKG_SEED)
from client import call, token, API
import load as seeds
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from people import STAND_BROKER, dev_people


INSTALL = ("base", "shell")   # the Shell declares web.shell (the /panel files); it uses Base
STAND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "packages")   # STAND ONLY packages (packages/1_stand): never on a real deployment


def install_packages():
    """Base and the Shell from $PKG_PACKAGES through the real install (pkg.hot.everything, pkg install --all: plan, one batch, the landing on "all",
    plan again), as the operator. Refused or not landed -> the seed fails: a stand with no web.shell serves no /panel."""
    sys.path.insert(0, os.path.join(ROOT, "installer"))
    from pkg import wire
    from pkg.hot import everything
    from pkg.__main__ import install
    # everything() refuses an API that is not a stand (loopback, *.localhost, *.test) unless the stand's launcher exported
    # VEXA_STAND_ORIGIN for it: never set here, or pointing this script at a real brain would mark that brain a stand
    done = everything(wire.origin_of(API), packages_root(), token(seeds.OP), only=INSTALL, stand=True)
    bad = [d for d in done if not d.get("ok")]
    if len(done) != len(INSTALL) or bad: raise SystemExit("seed: package install failed: %s" % json.dumps(bad or done))
    print("packages installed as production installs them:", ", ".join("%s %s" % (d["package"], d["version"]) for d in done))
    # the stand's own: the fixed answers a real deployment's broker gives (GET /api/connections), Base read from $PKG_PACKAGES
    client = wire.Mcp(wire.origin_of(API), token(seeds.OP)).open()
    stand = install(client, [STAND, packages_root()], "stand", land=True)
    if not stand.get("ok"): raise SystemExit("seed: stand package install failed: %s" % json.dumps(stand))
    print("stand package installed:", stand["package"], stand["version"])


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
