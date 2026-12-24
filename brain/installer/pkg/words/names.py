"""The key and the name of everything a package makes."""
import hashlib
import json
import re
from dataclasses import dataclass

from pkg.read import BASE, Refused


@dataclass
class Found:
    """What a name means inside a package: what it is, the package that declares it, its own name there, and how it reads."""
    what: str          # "type", "shape", "flow", "connection", "mapping", or a vocabulary word: "LinkKind", "Collection", "Audience", "Act"
    package: object    # the PackageSpec that declares it
    name: str
    spec: object


def setup_key(package):
    """the release's own Setup: a landing is never taken back, so each release lands a Setup of its own"""
    return "setup:%s/%s" % (package.dir, package.line["version"])


def setup_version(package):
    """the Setup's numeric version, rising with each release: major * 10^4 + minor * 10^2 + patch. The core lands a Setup only
    with a number from 1 to 1,000,000 (core/sql/access/guard.sql), so each part stays below 100."""
    major, minor, patch = (int(p) for p in package.line["version"].split("."))
    if not (0 <= minor < 100 and 0 <= patch < 100 and 0 <= major < 100) or (major, minor, patch) == (0, 0, 0):
        raise Refused("%s: version %s: major, minor and patch are below 100 and not all 0, so it lands as one number from 1 to 1,000,000"
                      % (package.dir, package.line["version"]))
    return major * 10000 + minor * 100 + patch


def collection_key(package, name):
    """Base's collections are everyone's, at collection:<name>; any other package's own are under its folder; a declared key
    adopts the running brain's record in place"""
    spec = (package.vocab.get(name) or (None, {}))[1]
    if spec.get("key"):
        return spec["key"]
    slug = hyphenated(name)
    return "collection:" + slug if package.dir == BASE else "collection:%s/%s" % (package.dir, slug)


def group_key(package, name):
    return package.groups[name].get("key") or "group:%s/%s" % (package.dir, hyphenated(name))


def automation_key_of(package, class_name):
    """an Automation's seed key: automation:<package folder>/<ClassName hyphenated>"""
    return "automation:%s/%s" % (package.dir, hyphenated(class_name))


def connection_key(name):
    """a Connection's seed key, by its declared name"""
    return "connection:" + name


SPACE_REF = re.compile(r"@space\{([A-Za-z0-9_:/.\-]+)\|([A-Za-z0-9_:/.\-]+)\}")   # @space{<group key>|<key>}: install.resolve


def space_group_key(packages, package, name):
    """the key of the Group a Collection's space = <name> names: one this package declares, or one it imports"""
    if name in package.groups:
        return group_key(package, name)
    if name in package.imports:
        folder, original = package.imports[name]
        return space_group_key(packages, packages.get(folder), original)
    raise Refused("%s: space = %s, which is no Group declared here or imported" % (package.dir, name))


def collection_space(packages, package, name):
    """the key of the Group whose key space a Collection is keyed in, or None for one at the caller's own key"""
    space = ((package.vocab.get(name) or (None, {}))[1]).get("space")
    return space_group_key(packages, package, space) if space else None


def collection_ref(packages, package, name):
    """how a part names a Collection: @seed:<key>, or @space{<group key>|<key>} for one keyed in a Group's key space"""
    key, space = collection_key(package, name), collection_space(packages, package, name)
    return "@space{%s|%s}" % (space, key) if space else "@seed:" + key


def uses_closure(packages, package):
    """the packages this one uses, directly or through a dependency: {folder: PackageSpec}"""
    out, todo = {}, list(package.line.get("uses") or {})
    while todo:
        name = todo.pop().lower()
        if name in out:
            continue
        out[name] = packages.get(name)
        todo.extend(out[name].line.get("uses") or {})
    return out


def layer_of_package(packages, package):
    """its layer: Base's 0, else one above the highest it uses (read/folders.py layers, from the release's own uses)"""
    uses = package.line.get("uses") or {}
    return 0 if not uses else 1 + max(layer_of_package(packages, packages.get(u.lower())) for u in uses)


def dumps(value):
    return (json.dumps(value, ensure_ascii=False, indent=1) + "\n").encode()


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def snake(name):
    """StoryView -> story_view"""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def hyphenated(name):
    """AgentSessions -> agent-sessions"""
    return re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()


def plural(name):
    """Story -> Stories; AgentSession -> Agent sessions; OAuthConnection -> OAuth connections. A word starts at a capital
    after a small letter or digit, so a run of capitals stays one word (OAuth, URL, API) and keeps its case"""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).split()
    words = [words[0]] + [word if sum(c.isupper() for c in word) > 1 else word.lower() for word in words[1:]]
    last = words[-1]
    if last.endswith("y") and last[-2:-1] not in "aeiou":
        words[-1] = last[:-1] + "ies"
    else:
        words[-1] = last + ("es" if last.endswith("s") else "s")
    return " ".join(words)


def names_in(packages, package):
    """What reads a name inside this package's automations and mappings."""
    def stands_for(word):
        """what a class name stands for inside an automation or a mapping; a NAME the package lists, its values; a
        Connection's `events` (Conn.events), the event kinds it declares, so a condition reads them from their one declaration"""
        if word in package.lists:
            return list(package.lists[word])
        if "." in word:
            cls, attr = word.split(".", 1)
            try:
                found = packages.find(package, cls)
            except Refused:
                return None
            if found.what == "connection" and attr == "events" and found.spec.events:
                return list(found.spec.events)
            return None
        try:
            found = packages.find(package, word)
        except Refused:
            return None
        if found.what == "Collection":
            return collection_ref(packages, found.package, found.name)
        if found.what == "mapping":
            return "@seed:mapping:%s/%s" % (found.package.dir, hyphenated(found.name))
        if found.what == "connection":
            return found.spec.body.get("name")
        if found.what == "type":
            return found.name
        if found.what == "LinkKind" and "code" in found.spec:
            return found.spec["code"]
        return None
    return stands_for
