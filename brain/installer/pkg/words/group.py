"""Who: a Group, a Collection, an Audience, and an Act with the least right it needs."""
import ast
import json
import re

from pkg.read import BASE, Refused, assigned_name, body_lines, literal
from .grant import read_grants, set_once
from .names import collection_key, collection_space, group_key, hyphenated
from .part import add, seed

# Base's vocabulary: words only Base declares, so they mean the same thing in every package, save a Collection, which any package
# may declare as its own (filed under its folder: collection:<folder>/<name>). Each holds `key = literal` lines.
VOCABULARY = {
    "LinkKind": {"allowed": {"code", "core"}, "required": set()},
    "Collection": {"allowed": {"key", "name", "closed", "space", "readers", "grants", "each"}, "required": set()},   # each: True, every group that uses the package keeps its own (check_each); readers: see only, for other packages' automation identities (READER), on the package's own Collection: the install writes them as its see list, which the access plan shows   # name: what it is called (else the class name); key: the running brain's record it adopts in place; closed: {a group's id: [its members' ids]}, the only others who may hold it (install.check_closed); space: a Group (by class name) whose key space it is keyed in (compiler.collection_ref)
    "Audience": {"allowed": {"text", "rank", "changes", "holder"}, "required": {"text", "rank"}},
    "Act": {"allowed": {"needs"}, "required": {"needs"}},
}
NEEDS = ["review", "owner"]
LINK_CODES = (100, 999)
READER = re.compile(r"@identity:automations:[a-z][a-z0-9_]{0,39}"                    # a Collection's reader: another package's automations,
                    r"|@seed:automation-identity:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")   # by its folder name, or the adopted identity a package line names (Calendar's)
CORE_LINKS = ("in", "owned_by")  # the two core links a package may name: in passes a whole's sight to its parts, owned_by its end          # a package's link codes: below 100 are the core's own, and 110 is the landing link


def read_vocabulary(classdef, word, package, where):
    if package.dir != BASE and word != "Collection":          # a package's own Collection is where its automations work
        raise Refused("%s: %s %s is declared in Base only" % (where, word, classdef.name))
    rule, spec = VOCABULARY[word], {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name not in rule["allowed"]:
            raise Refused("%s: a %s holds only %s" % (where, word, ", ".join(sorted(rule["allowed"])) or "pass"))
        if word == "Collection" and name == "grants":
            if package.dir == BASE:          # a Collection of Base is no record of a package, so nothing would write the right
                raise Refused("%s: grants stands on a package's own Collection, never on one of Base" % where)
            for name, value in read_grants(line.value, word, where):
                set_once(spec, name, value, where)
                check_readers(spec, where)
            continue
        elif name in spec:
            raise Refused("%s: %s is said twice, by its own word or by grants: keep one" % (where, name))
        if word == "Collection" and name == "space":          # a class name, never a literal id: the Group is found at compile
            if not isinstance(line.value, ast.Name):
                raise Refused("%s: space = a Group's class name, declared here or imported" % where)
            spec[name] = line.value.id
            continue
        spec[name] = spec[name] if name in spec else literal(line.value, where)
        if word == "Collection" and name == "name" and not (isinstance(spec[name], str) and spec[name].strip()):
            raise Refused("%s: a Collection's name is the text it is called by" % where)
        if word == "Collection" and name == "readers":
            check_readers(spec, where)
    if "each" in spec:
        check_each(spec, package, where)
    missing = rule["required"] - set(spec)
    if missing:
        raise Refused("%s: %s %s needs %s" % (where, word, classdef.name, ", ".join(sorted(missing))))
    if word == "Act" and spec["needs"] not in NEEDS:
        raise Refused("%s: needs is one of %s" % (where, ", ".join(NEEDS)))
    if word == "LinkKind":
        if ("code" in spec) == ("core" in spec):
            raise Refused("%s: a LinkKind holds a code of its own, or core = the core's links it compiles to" % where)
        if "core" in spec:
            if not (isinstance(spec["core"], list) and spec["core"] and set(spec["core"]) <= set(CORE_LINKS)):
                raise Refused("%s: core names %s" % (where, " and ".join(CORE_LINKS)))
            package.vocab[classdef.name] = (word, spec)
            return
        code = spec["code"]
        if not (isinstance(code, int) and LINK_CODES[0] <= code <= LINK_CODES[1]) or code == 110:
            raise Refused("%s: a link code is %d to %d, never 110: below 100 is the core's own, 110 is landing" % ((where,) + LINK_CODES))
    package.vocab[classdef.name] = (word, spec)


def check_each(spec, package, where):
    """A Collection that every group keeps for itself is seen by whoever has the package, for the brain then takes each to the one of their
    own group: what is filed in a group's own is seen in that group alone. So nobody is named beside it"""
    if spec["each"] is not True:
        raise Refused("%s: each = True, or leave it out" % where)
    if package.dir == BASE or set(spec) & {"closed", "space", "readers", "groups"}:
        raise Refused("%s: a Collection with each = True is a package's own, kept by every group for itself: it names no closed, space, readers or grants" % where)


def check_readers(spec, where):
    """A Collection's readers see only, never change; package identities only, never a person, group or all"""
    r = spec.get("readers", ["@identity:automations:none"])
    if not (isinstance(r, list) and 1 <= len(r) <= 8 and len(set(r)) == len(r)
            and all(isinstance(x, str) and READER.fullmatch(x) for x in r)):
        raise Refused("%s: readers = [\"@identity:automations:<a package's folder name>\" or \"@seed:automation-identity:<uuid>\", ...], 1 to 8, each once: "
                      "other packages' automations, never a person, a group or all" % where)


SEED_KEY_TEXT = re.compile(r"^[a-z][a-z0-9_-]*(:[A-Za-z0-9_./-]+)+$")


def read_group_class(classdef, word, package, where):
    """`class Writers(Group): key = "meetings:group"`: a group the package makes and holds, at key = the running brain's
    record it adopts in place (else group:<folder>/<name>); name = what it is called (else the class name); text = who its members
    are and what its key space holds, kept on the record. Persons are added by their own consent or by the operator, never by
    the package. members = ["@automation"] puts THIS package's own automation identity in
    its own Group, and nothing else: no id, no other token. The compiler refuses it when the package has no automation identity
    (group_members), the brain when the Group is another package's; the membership is
    the package's own record, ended by the next install that drops the token and by the package's end."""
    spec = {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name == "grants":
            for older, value in read_grants(line.value, "Group", where):
                set_once(spec, older, value, where)
            continue
        if name not in ("key", "name", "text", "members"):
            raise Refused("%s: a Group holds key, name, text, members and grants" % where)
        set_once(spec, name, literal(line.value, where), where)
        if name == "text" and not (isinstance(spec[name], str) and 0 < len(spec[name]) <= 1000):
            raise Refused("%s: a Group's text says who its members are, in at most 1000 characters" % where)
    if "key" in spec and not (isinstance(spec["key"], str) and SEED_KEY_TEXT.match(spec["key"])):
        raise Refused("%s: a Group's key is a seed key such as meetings:group" % where)
    if spec.get("key") in ("operator:group",):
        raise Refused("%s: operator:group is the core's, never a package's" % where)
    if "members" in spec:
        if spec["members"] != [AUTOMATION_MEMBER]:
            raise Refused('%s: a Group\'s members is ["%s"] alone, this package\'s own automation identity: a person joins by '
                          "their own consent or the operator's press, never by the package" % (where, AUTOMATION_MEMBER))
        if isinstance(spec.get("key"), str) and spec["key"].startswith(CORE_GROUP_KEYS):
            raise Refused("%s: %s is a core access group: no package puts a member in it" % (where, spec["key"]))
    package.groups[classdef.name] = spec


AUTOMATION_MEMBER = "@automation"           # a Group's members: this package's own automation identity, the one token
CORE_GROUP_KEYS = ("operator:", "core:", "worker:", "group:audiences/", "account-group:", "all:", "everyone:")   # the core's own groups and the


def base_value(packages, package, where):
    """resolve(word, name) for a Flow's who and act: a Base Audience that may change, or a Base Act"""
    def resolve(word, name):
        found = packages.find(package, name)
        if word == "who":
            if found.what != "Audience":
                raise Refused("%s: who=%s, which is no Audience Base declares" % (where, name))
            if found.spec.get("changes") is False:
                raise Refused("%s: who=%s; that audience may see, never move" % (where, name))
            return found.spec["text"]
        if found.what != "Act":
            raise Refused("%s: act=%s, which is no Act Base declares" % (where, name))
        return found.name
    return resolve


def audiences_of(packages, package):
    """the mapping the Audiences package declares: [{name, key, gets, signup?, run_by}], each package it gets one that exists.
    An audience is a core Group at key group:audiences/<slug>: a person is in it by the core's own member link, never a second
    membership primitive"""
    out = []
    for name, spec in (package.line.get("audiences") or {}).items():
        for got in spec["gets"]:
            if not packages.files_of(got.lower()):
                raise Refused("%s: audience %r gets %r, which is no package" % (package.dir, name, got))
        one = {"name": name, "key": "group:audiences/" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
               "gets": list(spec["gets"]), "run_by": spec.get("run_by", "operator")}
        if spec.get("signup"):
            one["signup"] = spec["signup"]
        out.append(one)
    return out


def members_of(parts):
    """[[the identity's key, a Group's key]] for every member link the release writes (identity.json's seed member_of), keys as
    the seeds say them"""
    if "identity.json.seed.json" not in parts:
        return []
    found = json.loads(parts["identity.json.seed.json"])
    return [[found["key"], g[len("@seed:"):]] for g in found.get("member_of") or []]


def rights_of(package):
    """[[a Group's key, a Collection's key, "see" or "change"]]: every right the release gives the package's own Groups, sorted"""
    return sorted([group_key(package, name), collection_key(package, collection), right]
                  for collection, (word, spec) in package.vocab.items() if word == "Collection" for name, right in spec.get("groups") or ())


def group_members(package):
    """{class name: key} of the package's own Groups whose members = ["@automation"] (read_group_class): the package's own
    automation identity is a member of each. Never a core access group, at any key"""
    out = {}
    if any(spec.get("members") == [AUTOMATION_MEMBER] for spec in package.groups.values()) \
            and str(package.line["name"]).lower() != package.dir:
        raise Refused('%s: Package("%s"): members = ["@automation"] needs the package named as its folder (%s): what it owns is '
                      "read by the folder" % (package.dir, package.line["name"], package.dir))
    for name, spec in package.groups.items():
        if spec.get("members") == [AUTOMATION_MEMBER]:
            key = group_key(package, name)
            if key == "operator:group" or key.startswith(CORE_GROUP_KEYS):
                raise Refused("%s: Group %s is at %s, a core access group: no package puts a member in it" % (package.dir, name, key))
            out[name] = key
    return out


def add_groups(package, parts):
    """the package's own Groups: each sees itself, the operator's group changes it; returns the @seed refs it holds"""
    held = []
    for name, spec in package.groups.items():
        key = group_key(package, name)
        body = {"kind": "Group", "name": spec.get("name") or name, "shape": "Group/1"}
        if spec.get("text"):
            body["text"] = spec["text"]
        add(parts, "groups/%s.json" % hyphenated(name), body,
            seed(key, 2, see=("@seed:" + key,)))
        held.append("@seed:" + key)
    return held


def group_rights(package, collection, spec):
    """{right: [@seed refs]} of the package's own Groups on its own Collection (`grants`, words/grant.py). Refused for a name that is no
    Group of this package, for a core access group at any key, and beside `closed`, which already says everyone who may hold it"""
    where, out = "%s: Collection %s" % (package.dir, collection), {"see": [], "change": []}
    for name, right in spec.get("groups") or ():
        if name not in package.groups:
            raise Refused("%s: Grant(\"group:%s\", ...) names no Group this package declares" % (where, name))
        key = group_key(package, name)
        if key.startswith(CORE_GROUP_KEYS):
            raise Refused("%s: Group %s is at %s, a core access group: no package gives it a right" % (where, name, key))
        if "closed" in spec:
            raise Refused("%s: closed already names everyone who may hold it: no Grant to a Group beside it" % where)
        if "space" in spec:          # the release names the Collection by its key alone, and an update would not find it in that Group's key space
            raise Refused("%s: a Collection kept in a Group's key space takes no Grant to a Group" % where)
        out[right].append("@seed:" + key)
    return out


def add_collections(packages, package, parts, change=()):
    """A Group for each audience, and the package's own Collections, each at its key and in its key space, changed by `change`."""
    # each audience a core Group, changed by who runs it (the operator's group): it adds and removes members (the core's member
    # link, kind 1). Seen by no one else: a grant on a group shows its member list (08-walls closure_see), and a member needs no
    # sight of the group to be in it (whoami lists it). Never filed in a collection (27-filing F4); it holds no grant, so being
    # in it shares nothing
    for audience in audiences_of(packages, package):
        add(parts, "groups/%s.json" % audience["key"].rsplit("/", 1)[-1],
            {"kind": "Group", "name": audience["name"]}, seed(audience["key"], 27, see=()))
    for collection, spec in ((n, s) for n, (word, s) in package.vocab.items() if word == "Collection" and package.dir != BASE):
        rights = group_rights(package, collection, spec)
        part_seed = seed(collection_key(package, collection), 27, see=(("all",) if spec.get("each") else ()) + tuple(spec.get("readers") or ()) + tuple(rights["see"]),
                         change=tuple(change) + tuple(rights["change"]))   # readers: see only
        space = collection_space(packages, package, collection)
        if space:
            part_seed["space"] = space          # made in that Group's key space (records.py, `space`)
        if "closed" in spec:
            part_seed["closed"] = spec["closed"]
        add(parts, "collections/%s.json" % hyphenated(collection), {"kind": "Collection", "name": spec.get("name") or collection, "shape": "Collection/1", **({"each": True} if spec.get("each") else {})}, part_seed)
