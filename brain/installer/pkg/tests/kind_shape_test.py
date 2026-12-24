"""python3 installer/pkg/tests/kind_shape_test.py · every compiled Kind/2 against the core's own shape checker.

The core checks every write against a Kind/2 with b2_kind_bad (the Kind itself, at landing) and b2_shape (each body). Both are
plain SQL functions; this test lifts them word for word out of the core's sql (brain/core/sql when materialised, else core/sql),
loads them into a throwaway Postgres, and runs:
  - every Kind/2 of every package (the packages folder, PKG_PACKAGES): b2_kind_bad finds nothing;
  - a sample record per Type, a value of the type its Kind says in every field (a number in an integer Field): b2_shape finds
    nothing and no field is undeclared;
  - every Seeded record (a ViewWords, say) against the Kind/2 of its kind: the same.
So a Field kind_field compiles to the wrong type (W1/W1b: ViewWords.layer as a string) fails here, not at the live install.
Without Postgres binaries (initdb, pg_ctl, psql) the core half is skipped, said so, and the pure checks still run."""
import json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import OPEN, FULL as PACKAGES
from pkg.disk import from_disk, folders
from pkg.compiler import compile_package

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

# ── the core's own checker ──────────────────────────────────────────────────────────────────────────────────────────────
def core_sql():
    for root in (os.path.join(OPEN, "core", "sql"),):
        p = os.path.join(root, "packages", "kinds.sql")
        if os.path.isfile(p):
            src = open(p, encoding="utf-8").read()
            fns = [re.search(r"CREATE FUNCTION %s\(.*?\$\$;" % n, src, re.S) for n in ("b2_kind_bad", "b2_shape")]
            if all(fns):
                return p, "\n".join(m.group(0) for m in fns)
    return None, None

where, functions = core_sql()
tools = [shutil.which(t) for t in ("initdb", "pg_ctl", "psql")]
if not functions or not all(tools):
    print("skip the core's checker:", "no core/sql/packages/kinds.sql with b2_kind_bad and b2_shape" if not functions else "no initdb/pg_ctl/psql")
else:
    tmp = tempfile.mkdtemp(prefix="ks")
    env = dict(os.environ, LC_ALL="C", LANG="C")                     # the postmaster refuses an unset or invalid locale
    data, sock = os.path.join(tmp, "d"), tmp
    try:
        subprocess.run([tools[0], "-D", data, "-A", "trust", "-U", "postgres", "--no-sync", "--no-locale",
                        "-E", "UTF8"], check=True, capture_output=True, env=env)
        subprocess.run([tools[1], "-D", data, "-w", "-l", os.path.join(tmp, "log"), "-o",
                        "-k %s -c listen_addresses='' -p 5499 -F" % sock, "start"], check=True, capture_output=True, env=env)
        rows = json.dumps([{"l": l, "k": k, "b": b} for l, k, b in cases])
        assert "$j$" not in rows
        sql = functions + """
SELECT x->>'l', coalesce(b2_kind_bad(x->'k'), ''), array_to_string(b2_shape(x->'b', x->'k', NULL), ',')
FROM jsonb_array_elements($j$%s$j$::jsonb) x;""" % rows
        out = subprocess.run([tools[2], "-h", sock, "-p", "5499", "-U", "postgres", "-d", "postgres", "-At", "-F", "\t",
                              "-v", "ON_ERROR_STOP=1", "-q"], input=sql, text=True, capture_output=True, env=env)
        check("the core's b2_kind_bad and b2_shape load and run (%s)" % os.path.relpath(where, os.path.dirname(OPEN)),
              out.returncode == 0, out.stderr)
        got = {l: (bad, shape) for l, bad, shape in (line.split("\t") for line in out.stdout.splitlines() if line)}
        for label, _, _ in cases:
            bad, shape = got.get(label, ("missing", "missing"))
            if "must be refused" in label:
                check("core: " + label, shape == "type:layer", shape)
            else:
                check("core: %s: the Kind lands (b2_kind_bad)" % label, bad == "", bad)
                check("core: %s: the record meets its Kind (b2_shape)" % label, shape == "", shape)
    except subprocess.CalledProcessError as e:
        check("a throwaway Postgres starts", False, (e.cmd[0], e.stderr.decode(errors="replace")[-400:]))
    finally:
        subprocess.run([tools[1], "-D", data, "-m", "immediate", "stop"], capture_output=True, env=env)
        shutil.rmtree(tmp, ignore_errors=True)

print("\n%d failed" % len(fails) if fails else "\nall pass")
sys.exit(1 if fails else 0)
