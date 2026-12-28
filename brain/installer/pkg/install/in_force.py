"""What the brain keeps of a package: which version is in force, and the files each release was made from.

    installed:starter              {"kind": "Installed", "version": <version>, "release": "Starter@<version>", ...}
    release:Starter@<version>      the release: its digest, and its files

Both are records of the release itself, so they are written with it. An earlier release's record is ended, and can still be read.
"""
import concurrent.futures
import hashlib
import json

from pkg import release
from pkg.read import Refused, check_update, package_line
from pkg.words import KIND
from .versions import above, next_patch, satisfies, with_version


def installed(brain, package, here=True):
    """What is in force of a package, or None. At a group: what is in force at it, or with here=False at it or the nearest place above"""
    return brain.read("installed:" + package.lower(), here=here)


def last(brain, package):
    """What was in force last, of a package that has ended too: versions go on from there"""
    return brain.read("installed:" + package.lower(), ended=True, here=True)


def names_in_force(brain, package):
    """{sort: [names]} that the release in force of a package holds at this place; {} when none is"""
    record = installed(brain, package)
    held = brain.read("release:" + record["release"], ended=True, here=True) if record and record.get("release") else None
    return (held or {}).get("names") or {}


def ahead(brain, names):
    """What an install asks of the brain in any case, together: the release of every package in force, and of those named here their
    types and the release that would come next, which is there already when an earlier one was taken back"""
    bodies = brain.every("Installed", leads=lambda body: ["release:%s" % body.get("release"), "operator:limits"], beside=(KIND,))
    named = [body for body in bodies if body.get("release") and str(body.get("package")).lower() in names]
    keys = []
    for body in named:
        held = brain.read("release:" + body["release"], ended=True) or {}
        keys += ["type:" + name for name in (held.get("names") or {}).get("Type", ())] + [held.get("base")]
        keys += ["release:%s@%s" % (body["package"], next_patch(body["version"]))] if body.get("version") else []
    keys += ["installed:" + name for name in names]       # what was in force last, also of one not in force now (stamped)
    keys += [release.PACKAGES] if brain.at else []        # at a group, whether it lists its packages itself (install.unlisted)
    brain.ahead([key for key in keys if key])


def in_force(brain, package) -> dict:
    """The same; refused when the package is not installed"""
    record = installed(brain, package)
    if record is None:
        raise Refused("%s is not installed on this brain" % package)
    return record


def files_of(brain, name, digest=None) -> dict[str, bytes]:
    """{path: bytes} of the release of that name (Starter@1.0.0). A release may keep only what differs from an earlier one: the rest
    is read from there, each file by its sha256. Refused when one is missing or differs, or when it is not the release of that digest."""
    package = name.partition("@")[0]
    held = brain.read("release:" + name, ended=True)
    if held is None:
        raise Refused("this brain does not keep %s" % name)
    if digest is not None and held.get("digest") != digest:
        raise Refused("release:%s is not the release that is in force" % name)
    files = dict(held["files"])
    if held.get("base"):
        base = brain.read(held["base"], ended=True) or {}
        if base.get("package") != package or base.get("base") or not isinstance(base.get("files"), dict):
            raise Refused("%s is kept against %s, which is not a whole release of it" % (name, held["base"]))
        for path, sha in (held.get("same") or {}).items():
            text = base["files"].get(path)
            if path in files or text is None or hashlib.sha256(text.encode()).hexdigest() != sha:
                raise Refused("%s of %s is not in %s as it was kept" % (path, name, held["base"]))
            files[path] = text
    return {path: text.encode() for path, text in files.items()}


def only_what_differs(brain, record, before):
    """The record of a new release, with the files that differ from the release in force, and of the rest their sha256: a large package
    does not write megabytes for two changed files. A reader reads one earlier release at most, so this one is kept against one that
    is whole; when more than half the bytes differ, it is whole itself. The same release again is the record the brain has."""
    if before is None:
        return record
    held = brain.read(record["key"], ended=True, here=True)
    if held and held.get("digest") == record["body"]["digest"]:
        return dict(record, body=held)
    key = "release:" + before["release"]
    whole = brain.read(key, ended=True, here=True) or {}
    if whole.get("base"):
        key = whole["base"]
        whole = brain.read(key, ended=True, here=True) or {}
    if whole.get("package") != record["body"]["package"] or whole.get("base") or not isinstance(whole.get("files"), dict):
        return record
    files = record["body"]["files"]
    differ = {path: text for path, text in files.items() if path == "package.py" or whole["files"].get(path) != text}
    if 2 * sum(map(len, differ.values())) >= sum(map(len, files.values())):
        return record
    same = {path: hashlib.sha256(text.encode()).hexdigest() for path, text in files.items() if path not in differ}
    return dict(record, body=dict(record["body"], files=differ, same=same, base=key))


def written_files(files) -> dict[str, bytes]:
    """Of the files kept, the ones an author wrote: what the compiler makes itself is made again"""
    return {path: content for path, content in files.items() if path not in release.GENERATED}


def used_as_in_force(brain, sources, named):
    """What compile_package reads from: `sources` for the packages named, and for any other the files of its release in force, so
    nothing is made against what the brain does not have. A package only mentioned, and not used, may be absent there: then its
    folder is read."""
    held = {}

    def files(name):
        if name in named:
            return sources(name)
        if name not in held:
            record = installed(brain, name, here=False)
            held[name] = whole(files_of(brain, record["release"], record.get("digest", "")), files, sources, name, record) if record else sources(name)
        return held[name]

    return files


def whole(files, files_for, sources, name, record):
    """The files kept, when they make the release they were kept for. An older installer kept a release without its modules: then the
    folder's own files stand in, but only when they make that very release. Anything else is refused by name."""
    folder = sources(name) or {}
    have = set(files) | {path[len("src/"):] for path in files if path.startswith("src/")}
    lacks = sorted(path for path in set(folder) - have if path.endswith(".py"))
    if not lacks:
        return files
    for one in (written_files(files), with_version(folder, record["version"])):
        try:
            if json.loads(compiled(files_for, name, one)["release.json"])["digest"] == record["digest"]:
                return one
        except Refused:
            continue
    raise Refused("this brain has %s %s, whose release lacks %s, and the folder %s is not that release"
                  % (record["package"], record["version"], ", ".join(lacks), name))


def check_uses(brain, made):
    """Each package a release uses and does not bring along is in force, at a version in its range. The brain refuses the same;
    asked here, it is said before the brain has judged the whole request."""
    coming = {one["package"]: one["version"] for one in made}
    for one in made:
        for used, wanted in one["uses"].items():
            have = coming.get(used) or (installed(brain, used, here=False) or {}).get("version")
            if not have or not satisfies(have, wanted):
                raise Refused("%s uses %s %s, this brain has %s" % (one["package"], used, wanted, have or "none"))


def check_used_by(brain, made, refusing=True, leave=()):
    """Each package in force that uses one of these releases, and does not come along with them, finds the new version inside the range
    it uses it by. Refused when it does not, before the brain is asked; on the way back (refusing=False), which is never held, and for
    a package the operator names in `leave`, it is said instead. At a group the packages above it are not asked: they go on with what is
    in force there. -> {package: [what its author is told]}"""
    coming, leave = {one["package"].lower(): one for one in made}, {name.lower() for name in leave}
    users = [body for body in brain.every("Installed", here=True) if body.get("release") and str(body.get("package")).lower() not in coming]
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        held = list(pool.map(lambda body: brain.read("release:" + body["release"], ended=True), users))
    notes = {}
    for body, release_held in zip(users, held):
        if release_held is None:
            why = ("%s is in force as %s, whose release this brain does not give back: which range it uses the coming packages by is not "
                   "known" % (body["package"], body["release"]))
            if refusing and body["package"].lower() not in leave:
                raise Refused(why + "; name it in --outside-range to go on")
            for one in made:
                notes.setdefault(one["package"], []).append(why)
            continue
        for used, wanted in sorted((release_held.get("uses") or {}).items()):
            one = coming.get(used.lower())
            if one and not satisfies(one["version"], wanted):
                why = ("%s uses %s %s, and %s %s is outside it: install %s with a range that holds it in the same request, or end %s first"
                       % (body["package"], used, wanted, one["package"], one["version"], body["package"], body["package"]))
                if refusing and body["package"].lower() not in leave:
                    raise Refused(why + ", or name it in --outside-range")
                notes.setdefault(one["package"], []).append(why)
    return notes


def stamped(brain, files_for, name, provider=None):
    """(the package's files under the version they come into force as, their release). The number in package.py is a floor: above the
    one in force it is taken; else the version in force stands when these files are that very release, and the next one when not."""
    files = files_for(name)
    record, declared = last(brain, name), package_line(name, files)["version"]
    if record is None or above(declared, record["version"]):
        return files, compiled(files_for, name, files, provider)
    same = with_version(files, record["version"])
    made = compiled(files_for, name, same, provider)
    if json.loads(made["release.json"])["digest"] == record.get("digest"):
        return same, made
    new = with_version(files, next_patch(record["version"]))
    return new, compiled(files_for, name, new, provider)


def compiled(files_for, name, files, provider=None):
    return release.compile_package(lambda folder: files if folder == name else files_for(folder), name, provider)


def check_types(brain, parts, name):
    """A type in force keeps its word: a field that goes stays in `retired_fields`, a relation keeps its direction and its target, and
    a strict type stays strict. A type that an earlier release dropped, or one of another package that has ended, is asked for too, since
    its records are still there. Nothing is asked when this very release is in force. Answers what the author should know: the fields
    that go, which records people have may still hold, and what moves in who sees and changes the records."""
    record = last(brain, name)
    if record and installed(brain, name) and record.get("digest") == json.loads(parts["release.json"])["digest"]:
        return []
    types = [json.loads(text) for path, text in parts.items() if path.startswith("types/") and not path.endswith(".seed.json")]
    brain.ahead(["type:" + body["name"] for body in types])       # in one answer, not one request a type
    notes = []
    for new in types:
        old = brain.read("type:" + new["name"], ended=True, here=True)
        if old:
            check_update(old, new)
            gone = sorted(field_paths(old.get("fields")) - field_paths(new.get("fields")))
            notes += ["%s takes away %s of %s" % (name, ", ".join(gone), new["name"])] if gone else []
            words = release.rights_moved(old, new)
            notes += ["%s moves who sees and changes each %s: %s" % (name, new["name"], ", ".join(words))] if words else []
    return notes


def field_paths(fields, at=""):
    """Every field of a type, those inside a shape too: `words.text` for the field `text` of a list `words`"""
    out = set()
    for name, spec in (fields or {}).items():
        out.add(at + name)
        shape = spec.get("shape") if isinstance(spec, dict) else None
        shape = shape[0] if isinstance(shape, list) and shape else shape
        if isinstance(shape, dict):
            out |= field_paths(shape, at + name + ".")
    return out
