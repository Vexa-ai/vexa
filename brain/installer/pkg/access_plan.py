"""What an install may change in who can see or change records, said in its plan.

the install wrapper reads access from pkg's plan keys: any key it does not know is access, and needs a security review on
the install's patch sha256 before anything is written. So pkg states it: the plan's report carries `access`, a list of what in
this release may change who sees or changes records, judged part by part against the release that is installed now (its own
compile, so a version bump alone says nothing). Fail closed: a part of a sort not named here, or an installed release that
cannot be compiled again, is said too.

The cases:
  1. an existing kind's Access (access, written_by, read_from, included), wider or narrower       -> types/
  2. a new kind whose Access is wider than ThePerson (the person who made a record sees and changes it)   -> types/
  3. any automation, tool or link that writes a see, change, grant or member link                -> tools/, automations/, seeds
  4. an "in" filing into a Collection the package does not ship, or a seed record filed into a shared one -> seeds; and any new
     seed record that anyone but the one who made it sees or changes
     A seeded record everyone sees (Seeded public = True) is said per record, "public: <key>", and "public no longer: <key>"
     when a later release drops the word or the record
  5. a tool or automation that runs as the package's identity or the operator, not the caller   -> automations/ (every one runs
     as the package's identity), mappings/ (what they write), identity.json, tools/ with lease or run_as
  6. a held id or declaration added or changed                                                    -> declarations/, release.json
  7. a view, query tool or route that reads another package's kinds or other people's records by anything but the caller's
     own sight                                                                                   -> types/ read_from, tools/ with
     lease or run_as (a tool's find runs with the caller's own sight)
  8. a Connection or broker route                                                                 -> connections/, tools/ op
     connection, release.json connections
"""
import json
import re

THE_PERSON = {"see": "the person", "change": "the person"}
TYPE_ACCESS = ("access", "written_by", "read_from", "included")   # what of a Type decides who sees, changes or reads records
ACCESS_LINKS = {1, 2, 3, 4, 6, 7, "member", "see", "change", "grant", "owned_by", "same_as", "keeps"}   # core/sql 05, 84
RELEASE_ACCESS = ("held", "held_automations", "connections", "members")      # release.json: what of it decides access
SETUP_ACCESS = ("owns", "holds", "declares")                      # setup.json: what it owns, the ids it holds, what it declares
SEED_ACCESS = ("see", "change", "in", "space", "closed", "owns", "member_of")  # a seed: who sees, changes, holds or owns the record,
# and the Groups it is a member of (the package's identity in its own Group: members = ["@automation"])
SOURCE = ("package.py", "records/", "practices/", "files/")      # said by other parts: package.py is what the parts are compiled
# from; records and practices are the package's own content, their filings and grants are their seeds
SCHEMA_SEED = {"see": ["all"], "change": ["@seed:operator:group"]}   # how the compiler files the records it makes for every
# package: each kind's Kind and Type record and the release's Setup are seen by all and changed by the operator group. They
# change nobody's sight of anyone's records (a Type's own Access is judged under types/), so a first install, or a new kind,
# is not an ask for them
GENERATED = re.compile(r"^(kinds|types|tools)/([A-Za-z0-9_]+)\.json\.seed\.json$")
VERSIONED = re.compile(r'((?:setup|declaration):[A-Za-z0-9_.-]+)/[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+-]*')


def plain(content):
    """a part's text with its version taken out: a Setup and a declaration are keyed per version, so a bump alone moves them"""
    text = content.decode() if isinstance(content, (bytes, bytearray)) else str(content)
    return VERSIONED.sub(r"\1/V", text)


def body(content):
    try:
        return json.loads(plain(content))
    except ValueError:
        return None


def seed_keys(parts):
    return {(body(c) or {}).get("key") for p, c in parts.items() if p.endswith(".seed.json")} - {None}


def empty(value):
    return value is None or value == [] or value == {} or value == ""


def generated(path, seed, own, fresh):
    """a seed exactly as the compiler makes it for every package: the Kind or Type record of a kind new in this release (key
    kind:<K> or type:<K> at kinds/<K>.json or types/<K>.json, K in this release.json's kinds or types and not in the installed
    one's), the record of a tool new in this release (key tool:<package>/<T> at tools/<T>.json, T in its tools and not the
    installed one's: what the tool writes is judged under tools/, by tool_access: a count that fires on
    every new tool trains reviewers to skip it), or this release's own Setup (setup.json, its key release.json's setup), filed as SCHEMA_SEED, in nothing but the
    package's own records, with nothing else of SEED_ACCESS. fresh: {"kinds": .., "types": .., "setup": ..} (new_names).
    Anything else of it stays said"""
    if not isinstance(seed, dict) or not isinstance(seed.get("key"), str):
        return False
    m = GENERATED.match(path)
    if m:
        want = "%s:%s" % (m.group(1)[:-1], m.group(2)) if m.group(1) != "tools" else "tool:%s/%s" % (fresh["package"], m.group(2))
        if m.group(2) not in fresh[m.group(1)] or seed["key"] != want or fresh["package"] is None and m.group(1) == "tools":
            return False                                # a tool's record: what it does is judged under tools/ (tool_access)
    elif not (path == "setup.json.seed.json" and isinstance(fresh["setup"], str) and seed["key"] == fresh["setup"]):
        return False
    if {k: seed.get(k) for k in ("see", "change")} != SCHEMA_SEED or outside(seed, own):
        return False
    return all(empty(seed.get(k)) for k in SEED_ACCESS if k not in ("see", "change", "in"))


def new_names(new, old):
    """what of this release the compiler made new: its kinds and types not in the installed release, and its Setup's key, as
    release.json says them (read through plain, as every seed is). A release.json not read: nothing is new, all stays said"""
    rn, ro = body(new.get("release.json") or "null"), body(old.get("release.json") or "null") if old else {}
    if not isinstance(rn, dict) or not isinstance(ro, dict):
        return {"kinds": set(), "types": set(), "tools": set(), "setup": None, "package": None}
    names = lambda r, k: {x for x in (r.get(k) or []) if isinstance(x, str)} if isinstance(r.get(k) or [], list) else set()
    return {"kinds": names(rn, "kinds") - names(ro, "kinds"), "types": names(rn, "types") - names(ro, "types"),
            "tools": names(rn, "tools") - names(ro, "tools"),
            "setup": rn.get("setup") if isinstance(rn.get("setup"), str) else None,
            "package": setup_package(rn.get("setup"))}   # tool keys name the package as its Setup does (tool:options/..)


def setup_package(key):
    """the package's name as its Setup's key says it (setup:<package>/<version>), the form tool keys use; else None"""
    m = re.match(r"^setup:([A-Za-z0-9_.-]+)/", key) if isinstance(key, str) else None
    return m.group(1) if m else None


def public(path, seed):
    """a seeded record (records/) that "all" sees: Seeded public = True"""
    return path.startswith("records/") and isinstance(seed, dict) and "all" in (seed.get("see") or [])


def outside(seed, own):
    """the "in" filings of a seed into what this package does not ship"""
    return sorted(t for t in seed.get("in") or [] if not (isinstance(t, str) and t.startswith("@seed:") and t[6:] in own))


def own_account(dst):
    """the one filing a tool may write unsaid: into the caller's own account collection ({"$account": <name>})"""
    return isinstance(dst, dict) and set(dst) == {"$account"}


def tool_access(tool):
    why = [k for k in ("lease", "run_as") if tool.get(k)]
    if not isinstance(tool.get("calls"), list):
        return why + ["calls not read"]                  # fail closed
    for op in tool["calls"]:
        if not isinstance(op, dict):
            why.append("a call not read")
            continue
        if op.get("op") in ("link", "unlink", "grant") and (op.get("op") == "grant" or op.get("kind") in ACCESS_LINKS):
            why.append("%s %s" % (op.get("op"), op.get("kind")))
        if op.get("op") in ("link", "unlink") and op.get("kind") in (5, "in") and not own_account(op.get("dst")):
            why.append("%s in %s" % (op.get("op"), json.dumps(op.get("dst"))[:60]))
        if op.get("op") == "connection":
            why.append("a Connection")
    return why


def said(new, old, own_kinds=()):
    """[what may change who sees or changes records]: new parts against old (None: nothing installed yet)"""
    old = old or {}
    own = seed_keys(new) | seed_keys(old)
    fresh = new_names(new, old)
    made = {(body(c) or {}).get("key") for p, c in new.items() if p not in old and GENERATED.match(p)
            and generated(p, body(c), own, fresh)}      # the Kind and Type records of kinds new in this release, as made
    out = []
    for path in sorted(set(new) | set(old)):
        n, o = new.get(path), old.get(path)
        if n is not None and o is not None and plain(n) == plain(o):
            continue
        what = "added" if o is None else "removed" if n is None else "changed"
        nb, ob = body(n) if n is not None else None, body(o) if o is not None else None
        if path.endswith(".json") and (n is not None and not isinstance(nb, dict) or o is not None and not isinstance(ob, dict)):
            out.append("%s %s: not read as JSON" % (path, what))   # fail closed
            continue
        if path.endswith(".seed.json"):
            if n is None:
                if public(path, ob):                        # a public record dropped: install.dropped_public ends "all"'s see
                    out.append("public no longer: %s (dropped)" % ob.get("key"))
                continue                                    # a part gone: its record retires, which the plan says (retired)
            seed, before = nb, ob or {}
            if public(path, seed) and not public(path, before):   # Seeded public = True: everyone sees this one record
                out.append("public: %s" % seed.get("key"))
            elif public(path, before) and not public(path, seed):
                out.append("public no longer: %s" % seed.get("key"))
            joined = sorted(set(seed.get("member_of") or []) - set(before.get("member_of") or []))
            left = sorted(set(before.get("member_of") or []) - set(seed.get("member_of") or []))
            if joined or left:                          # the core's member link: whatever the Group sees or changes, it does too
                out.append("%s: a member of its own Group%s%s (members = [\"@automation\"]): it sees and changes whatever any member "
                           "shares with that Group, not only this package's records" % (seed.get("key"),
                           " now: " + ", ".join(joined) if joined else "", "; no longer: " + ", ".join(left) if left else ""))
            if o is not None:
                moved = [k for k in SEED_ACCESS if seed.get(k) != before.get(k)]
                if moved:
                    out.append("%s: who sees, changes, holds or owns it moved (%s)" % (seed.get("key"), ", ".join(moved)))
            else:
                if generated(path, seed, own, fresh):
                    continue                            # a record the compiler makes for every package, filed as it always is
                if seed.get("see") or seed.get("change"):     # a new record: anyone but the one who made it sees or changes it
                    out.append("%s: new, seen by %s, changed by %s" % (seed.get("key"), json.dumps(seed.get("see") or []),
                                                                       json.dumps(seed.get("change") or [])))
                more = [k for k in ("space", "closed", "owns") if seed.get(k)]
                if more:
                    out.append("%s: new, with %s" % (seed.get("key"), ", ".join(more)))
                if outside(seed, own):
                    out.append("%s: filed in %s, which this package does not ship" % (seed.get("key"), ", ".join(outside(seed, own))))
            continue
        if path == "release.json":
            moved = [k for k in RELEASE_ACCESS if (nb or {}).get(k) != (ob or {}).get(k)
                     and not (empty((nb or {}).get(k)) and empty((ob or {}).get(k)))]   # none before, none now: nothing moved
            if moved:
                out.append("release: %s %s" % (", ".join(moved), what))
            continue
        if path == "setup.json":
            moved = [k for k in SETUP_ACCESS if (nb or {}).get(k) != (ob or {}).get(k)
                     and not (empty((nb or {}).get(k)) and empty((ob or {}).get(k)))]
            if "owns" in moved:                         # it owns, beside what it did, only the new kinds' records as made
                was, now = (ob or {}).get("owns") or [], (nb or {}).get("owns") or []
                if isinstance(was, list) and isinstance(now, list) and set(was) <= set(now) and set(now) - set(was) <= made:
                    moved.remove("owns")
            if moved:
                out.append("setup: %s %s" % (", ".join(moved), what))
            continue
        if path.startswith(SOURCE) or path.endswith(".py") or path.endswith(".md"):
            continue
        sort = path.split("/")[0]
        if sort == "types":
            if n is None:
                continue                                    # a Type removed: the plan's own stop says it (removes Kind)
            if o is None:
                access = {k: (nb or {}).get(k) for k in TYPE_ACCESS if (nb or {}).get(k)}
                if access != {"access": THE_PERSON}:
                    out.append("Type %s: new, its Access %s is not ThePerson's alone" % (
                        (nb or {}).get("name"), json.dumps(access, sort_keys=True)[:160]))
                continue
            moved = [k for k in TYPE_ACCESS if (nb or {}).get(k) != (ob or {}).get(k)]
            if moved:
                out.append("Type %s: %s changed" % ((nb or {}).get("name"), ", ".join(moved)))
            continue
        if sort == "kinds":
            continue                                        # a Kind's fields and mode: what fits, not who sees (types/ says that)
        if sort == "tools":
            if n is None:
                continue
            why = tool_access(nb or {})
            if why:
                out.append("tool %s %s: %s" % ((nb or {}).get("name"), what, ", ".join(sorted(set(why)))))
            continue
        if sort in ("automations", "mappings", "identity.json", "groups", "declarations", "connections", "collections"):
            name = (nb or ob or {}).get("name") or (nb or ob or {}).get("key") or path
            reason = {"automations": "runs as the package's identity, not the caller",
                      "mappings": "an automation writes records by it, as the package's identity",
                      "identity.json": "who runs as the package's identity",
                      "groups": "a Group: who is a member",
                      "declarations": "a declaration",
                      "connections": "a Connection",
                      "collections": "a Collection"}[sort]
            out.append("%s %s %s: %s" % (sort.rstrip("s").replace(".json", ""), name, what, reason))
            continue
        out.append("%s %s: a part pkg does not judge for access" % (path, what))   # fail closed
    return out


def stated(name, parts, B, files_of, compile_package, installed_files, holder=None):
    """the plan's `access`: this release's parts against the installed release's, compiled again the same way"""
    try:
        installed = B.read("installed:" + name)
        files = installed_files(B, name) if installed else None
    except Exception as e:                              # a release that cannot be read: fail closed
        return ["the installed release was not read (%s): everything counts" % type(e).__name__] + said(parts, None)
    if installed and files is None:                     # installed, but its release is not there to read: not a first install
        return ["installed:%s names a release that was not read: everything counts" % name] + said(parts, None)
    if files is None:
        return said(parts, None)
    from .compiler import GENERATED                     # a release holds the parts the compiler made (the Shell's ui/colors.css),
    files = {p: c for p, c in files.items() if p not in GENERATED}   # which a compile refuses as sent: 23 Shell installs (18 Dec) said "everything counts"
    made = {"facts.json"} | {"tools/%s.json" % h["name"] for h in (body(parts.get("release.json") or "null") or {}).get("held") or []
                             if isinstance(h, dict) and isinstance(h.get("name"), str)}   # held now (a release keeps no
    # release.json among its files); one held before and not now stays, and the compile fails closed as before
    files = {p: c for p, c in files.items() if p not in made}   # and the parts it writes as no record (its node facts, the tools it
    # holds): read back as sent, a compile refuses them, so every Base install said "everything counts"
    try:
        old = compile_package(lambda folder: files if folder == name else files_of(folder), name, holder)
    except Exception as e:
        return ["the installed release was not compiled again (%s: %s): everything counts" % (type(e).__name__, str(e)[:200])] + said(parts, None)
    return said(parts, old)
