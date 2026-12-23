"""pkg.compare · what packages made in brain A against brain B, record by record (an empty brain + main equals production).

    python3 -m pkg.compare <origin A> <origin B> <packages folder> [--token-a F] [--token-b F] [--out report.json]

A is the brain built from main (bin/check-empty), B is production; each is read as its own installer (a token file, else the signed-in
pkg token), read only. Records are matched by their package key: the id of a key is the installer's own (core_key_id), so each
side's ids are turned back into keys, and ids inside bodies are written as <key> before the bodies are compared.

Only the kinds packages make are read (KINDS). Each record is one line:
    same        key                       the same body on both
    DIFF        key  field, field         both have it, bodies differ in those top-level fields
    only-A      key                       made from main, not on B
    only-B      kind name version         on B, made by no package on main (an old release, a retired package)
Exit 1 when anything is not `same`.
"""
import json
import os
import re
import sys

from . import wire
from .__main__ import options
from .compiler import compile_package
from .disk import folders, from_disk

KINDS = ("Setup", "Installed", "PackageRelease", "Type", "Kind", "Tool", "Automation", "ShellFile", "PathMap", "Mapping")
REF = re.compile(r"@(?:seed|identity):([A-Za-z0-9_:/.\-]+)")
NOT_COMPARED = ("rev", "at", "by")          # bookkeeping fields a record may carry in its body: not what a package declares


def main_keys(root):
    """every key a package on main writes: its seeded parts, its release and its Installed record"""
    sources, keys = from_disk(root), set()
    for name in folders(root):
        parts = compile_package(sources, name)
        manifest = json.loads(parts["release.json"])
        keys |= {json.loads(content)["key"] for path, content in parts.items() if path.endswith(".seed.json")}
        for content in parts.values():          # keys named only inside bodies: @seed:<key>, @identity:<anchor key>
            keys |= set(REF.findall(content.decode("utf-8", "ignore") if isinstance(content, bytes) else content))
        keys |= {"installed:" + name, "release:%s@%s" % (manifest["package"], manifest["version"])}
    return keys


def as_dict(body):
    if isinstance(body, dict):
        return body
    try:
        return json.loads(body)
    except (TypeError, ValueError):
        return {"(text)": body}


def side(origin, token, keys):
    """{key: body with ids as <key>} and [(kind, name, version)] of the records no key names, read as the installer"""
    client = wire.Mcp(origin, token).open()
    brain = wire.LiveBrain(client)
    names = {brain.sid(k): k for k in keys}
    names.update({brain.sid("automation-identity:" + brain.sid(k)): "identity:" + k for k in keys})   # install.resolve's @identity
    names[brain.caller] = "<installer>"

    def keyed(value):
        if isinstance(value, str):
            for record_id, key in names.items():
                if record_id in value:
                    value = value.replace(record_id, "<%s>" % key)
            return value
        if isinstance(value, list):
            return [keyed(v) for v in value]
        if isinstance(value, dict):
            return {keyed(k): keyed(v) for k, v in value.items()}
        return value

    brain.of_kind_all(KINDS)
    found, other = {}, []
    for kind in KINDS:
        for record in brain.kinds.get(kind, []):
            if record.get("ended") or record.get("until"):
                continue
            body = as_dict(record.get("body"))
            key = names.get(record["id"])
            if key is None:
                other.append((kind, str(body.get("name") or body.get("package") or body.get("path") or record["id"]),
                              str(body.get("version", ""))))
            else:
                found[key] = keyed({k: v for k, v in body.items() if k not in NOT_COMPARED})
    return found, sorted(other)


def compare(a, b, other_b):
    lines = []
    for key in sorted(set(a) | set(b)):
        if key in a and key in b:
            if a[key] == b[key]:
                lines.append(("same", key, ""))
            else:
                fields = sorted(f for f in set(a[key]) | set(b[key]) if a[key].get(f) != b[key].get(f))
                lines.append(("DIFF", key, ", ".join(fields)))
        elif key in a:
            lines.append(("only-A", key, ""))
        else:
            lines.append(("DIFF", key, "on B at main's key, not made in A"))
    lines += [("only-B", "%s %s" % (kind, name), version) for kind, name, version in other_b]
    return lines


def main(args):
    named, words = options(args)
    if len(words) != 3:
        raise SystemExit(__doc__)
    token = lambda flag: open(named[flag]).read().strip() if named.get(flag) else None
    keys = main_keys(os.path.abspath(words[2]))
    a, other_a = side(wire.origin_of(words[0]), token("--token-a"), keys)
    b, other_b = side(wire.origin_of(words[1]), token("--token-b"), keys)
    lines = compare(a, b, other_b)
    lines += [("only-A?", "%s %s" % (kind, name), version) for kind, name, version in other_a]   # A made it at a key main does not name
    for state, what, detail in lines:
        if state != "same":
            print("%-8s %s  %s" % (state, what, detail))
    counts = {}
    for state, _, _ in lines:
        counts[state] = counts.get(state, 0) + 1
    print(json.dumps(counts))
    if named.get("--out"):
        with open(named["--out"], "w") as f:
            json.dump({"counts": counts, "lines": lines}, f, ensure_ascii=False, indent=1)
    return 0 if set(counts) <= {"same"} else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
