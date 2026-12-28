"""python3 installer/pkg/tests/kind_shape_test.py · every compiled Kind/2 against the core's own shape checker.

The core checks every write against a Kind/2 with core_kind_bad (the Kind itself, at landing) and core_kind_shape (each body). On a fresh
base of the core as it is (lib.fresh_db):
  - every Kind/2 of every package (the packages folder, PKG_PACKAGES): core_kind_bad finds nothing;
  - a sample record per Type, a value of the type its Kind says in every field (a number in an integer Field): core_kind_shape finds
    nothing and no field is undeclared;
  - every Seeded record (a ViewWords, say) against the Kind/2 of its kind: the same.
So a Field that compiles to the wrong type (ViewWords.layer as a string) fails here, not at the live install.
With no Postgres named, the core half says it did not run, and the pure checks still run."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import OPEN, FULL as PACKAGES
from pkg.read import from_disk, folders
from pkg.release import compile_package

fails = []
def check(name, ok, why=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)
    if not ok: fails.append(name)

ROOTS = [PACKAGES]
files_of = from_disk(*ROOTS)

# ── compile every package: its Kinds and its Seeded records ─────────────────────────────────────────────────────────────
kinds, seeded = {}, []
for name in sorted(folders(*ROOTS)):
    parts = compile_package(files_of, name)
    for path, raw in parts.items():
        if path.endswith(".seed.json"):
            continue
        if path.startswith("kinds/"):
            k = json.loads(raw)
            kinds[k["name"]] = (name, k)
        elif path.startswith("records/"):
            seeded.append((name, path, json.loads(raw)))
check("every package compiles, and their Kinds are Kind/2", kinds and all(k["shape"] == "Kind/2" for _, k in kinds.values()), sorted(kinds))

# ── the field ViewWords.layer: an integer Field is a number to the core, with no max (the core's max is a string's length) ──
vw = kinds["ViewWords"][1]["fields"]
check("ViewWords.layer compiles to {type: number}", vw["layer"] == {"type": "number"}, vw["layer"])

def sample(kind):
    """a record of the kind with a value of its type in every field: values[0] when listed, a Flow's start when it moves"""
    start = (kind.get("moves") or {}).get("start") or []
    out = {"kind": kind["name"]}
    for f, d in kind["fields"].items():
        if (kind.get("moves") or {}).get("field") == f and start:
            out[f] = start[0]
        elif d.get("values"):
            out[f] = d["values"][0]
        else:
            out[f] = {"string": "x", "number": 1, "boolean": True, "object": {}, "array": []}.get(d.get("type", "any"), "x")
    return out

cases = [("sample " + n, k, sample(k)) for n, (_, k) in sorted(kinds.items())]
for pkg, path, rec in seeded:
    if rec.get("kind") in kinds:
        cases.append(("seeded %s %s" % (pkg, path), kinds[rec["kind"]][1], rec))
cases.append(("ViewWords with a string layer (must be refused)", kinds["ViewWords"][1],
              {"kind": "ViewWords", "on": "type:Thing", "package": "P", "layer": "3"}))
check("there are seeded records checked, ViewWords among them", any(r.get("kind") == "ViewWords" for _, _, r in seeded), seeded)

for label, kind, rec in cases:
    extra = [f for f in rec if f not in ("kind", "shape") and f not in kind["fields"]]
    if "must be refused" not in label:
        check("%s: every field declared" % label, not extra, extra)

# ── the core's own checker, on a fresh base of the core as it is (lib.fresh_db; PGHOST/PGPORT/PGUSER/PGPASSWORD/PSQL name the server) ──
if not os.environ.get("PGHOST"):
    print("not run: the core's checker needs a Postgres named by PGHOST (the runner sets it)")
else:
    sys.path[:0] = [os.path.join(OPEN, "core", "tests"), os.path.join(OPEN, "shared", "stand")]
    import lib                                                        # noqa: E402
    su, _ = lib.fresh_db("kind_shape")
    rows = su.execute("""SELECT x->>'l', coalesce(core_kind_bad(x->'k'), ''), array_to_string(core_kind_shape(x->'b', x->'k', NULL), ',')
                         FROM jsonb_array_elements(%s::jsonb) x""", (json.dumps([{"l": l, "k": k, "b": b} for l, k, b in cases]),))
    got = {l: (bad, shape) for l, bad, shape in rows.fetchall()}
    for label, _, _ in cases:
        bad, shape = got.get(label, ("missing", "missing"))
        if "must be refused" in label:
            check("core: " + label, shape == "type:layer", shape)
        else:
            check("core: %s: the Kind lands (core_kind_bad)" % label, bad == "", bad)
            check("core: %s: the record meets its Kind (core_kind_shape)" % label, shape == "", shape)

print("\n%d failed" % len(fails) if fails else "\nall pass")
sys.exit(1 if fails else 0)
