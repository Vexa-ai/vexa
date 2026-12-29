"""From the names a person typed to the changes the brain is asked for.

    install   package folders -> read as text, never run -> release: every record each package will write. A package that is
              used and not named is read as the brain has it in force (in_force.py)
    back      the files the brain keeps of an earlier release (in_force.py), made again under the next version
    end       the version in force, and no records

It is one request (send/): the brain compares it with what it holds, and writes all of it or nothing. An install too large for one request
goes as several (install_in_parts of ../__main__.py), each such a request of its own, the packages others need first. A stop midway leaves in
force every part that was written and nothing of the others; the same command run again completes it, since what is in force has nothing to change.
"""
import concurrent.futures
import dataclasses
import json

from pkg import read, release
from pkg import packages_root
from pkg.send import Change
from . import broker_list, checks, declared, in_force
from .source import source_of
from .versions import next_patch, with_version


def releases(names, brain=None, roots=None):
    """[(package, its release)] of each package, a package after those it uses. With a brain, one that is used and not named is
    taken as it is in force there; with none (`build`), as the folder has it."""
    roots = roots or [packages_root()]
    sources, out = read.from_disk(*roots), []
    uses = {name: {used.lower() for used in line_of(sources, name).get("uses") or {}} for name in names}
    files, made = dict.fromkeys(names), {}
    reach = in_force.used_as_in_force(brain, lambda name: files.get(name) or sources(name), names) if brain else sources
    for name in by_use(uses):
        if brain:
            files[name], made[name] = in_force.stamped(brain, reach, name, lambda: checks.provider_of(brain, reach))
        else:
            made[name] = release.compile_package(sources, name)
        out.append((name, made[name]))
    return out


def givers_first(brain, made):
    """The releases as they are sent. A kind or a tool passes to another package once the first has given it up, so the one that gives stands
    before the one that takes, also when it uses it: what a release needs, the brain finds anywhere in the request. The others keep their order."""
    named = lambda names: {(sort, one) for sort in ("Kind", "tool") for one in names.get(sort, ())}
    coming = {name: named(json.loads(parts["release.json"]).get("names") or {}) for name, parts in made}
    had = {name: named(in_force.names_in_force(brain, name)) for name in (coming if len(made) > 1 else ())}
    after = {name: {giver for giver in had if giver != name and (had[giver] - coming[giver]) & (coming[name] - had[name])} for name in had}
    left, out = list(made), []
    while left:
        ready = next((one for one in left if not after.get(one[0], set()) & {name for name, _ in left}), None)
        if ready is None:
            raise read.Refused("%s take kinds or tools from one another: let one of them give up first, in an install of its own" % " and ".join(name for name, _ in left))
        out.append(ready)
        left.remove(ready)
    return out


def line_of(sources, name):
    files = sources(name)
    if files is None:
        raise read.Refused("no package %s here" % name)
    return read.package_line(name, files)


def changes_for(verb, names, brain, roots=None, outside_range=()):
    """[Change]: one for each package, in the order they come into force. outside_range: the packages in force that may be left using a
    coming one by a range that leaves it out (said, not refused)."""
    if verb == "end":
        return [Change(record["package"], record["version"]) for record in (in_force.in_force(brain, name) for name in dict.fromkeys(map(str.lower, names)))]
    if verb not in ("install", "back"):
        raise read.Refused("%s changes nothing: install, back or end" % verb)
    roots = roots or [packages_root()]
    folders = read.folders(*roots) if verb == "install" else {}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        sources = {name: pool.submit(source_of, folders[name]) for name in dict.fromkeys(names) if name in folders}      # git's part, beside the brain's
        in_force.ahead(brain, {name.partition("@")[0].lower() for name in names})
        made = releases(names, brain, roots) if verb == "install" else earlier(names, brain, roots)
        notes = refuse(brain, made, read.from_disk(*roots), back=verb == "back", outside_range=outside_range)
        changes = [change(brain, name, parts, sources[name].result() if name in sources else None, notes.get(name, ())) for name, parts in givers_first(brain, made)]
    if brain.at is None:
        broker_list.refuse_off_the_broker_list(changes)
        return changes
    return unlisted(brain, changes)


def unlisted(brain, changes):
    """The changes as a group takes them. What is in force of a package is listed in the collection of packages, and at a group that has
    none of its own that name is everyone's, where only the operator files. There the record stands at its key alone."""
    if brain.read(release.PACKAGES, here=True) or any(record["key"] == release.PACKAGES for one in changes for record in one.records):
        return changes
    return [dataclasses.replace(one, records=tuple({word: value for word, value in record.items() if word != "links"}
                                                   if record["key"].startswith("installed:") else record for record in one.records)) for one in changes]


def refuse(brain, made, sources, back=False, outside_range=()):
    """What the installer itself judges of these releases, whether they are new or were in force before. What it lets through and the
    author should know comes back, by package. Going back is never held by a range of a package that uses it, nor is an install for
    the packages outside_range names: that is only said."""
    manifests = [json.loads(parts["release.json"]) for _, parts in made]
    in_force.check_uses(brain, manifests)
    used_by = in_force.check_used_by(brain, manifests, refusing=not back, leave=outside_range)
    limits, notes = brain.read("operator:limits") or {}, {}
    for (name, parts), manifest in zip(made, manifests):
        notes[name] = [*used_by.get(manifest["package"], ()), *in_force.check_types(brain, parts, name)]
        checks.refuse_over_limits(limits, parts)
    checks.refuse_crowding(brain, made)
    checks.refuse_shared_provider(brain, made)
    nowhere = declared.refuse_undeclared(brain, made, sources)
    return {name: [*notes[name], *nowhere.get(name, ())] for name, _ in made}


def change(brain, name, parts, source=None, notes=()):
    """A release as it is sent, with what the author is told beside the brain's answer"""
    manifest, before = json.loads(parts["release.json"]), in_force.installed(brain, name)
    records = [in_force.only_what_differs(brain, record, before) if record["key"].startswith("release:") else record
               for record in release.records_of(parts)]
    return Change(manifest["package"], manifest["version"], tuple(records), manifest["uses"], source, notes=(*notes, *held(manifest)))


def held(manifest):
    """The tools a release carries and the brain does not offer, each with why"""
    return ["%s: the tool %s is not offered: %s" % (manifest["package"], one["name"], "; ".join(one["why"])) for one in manifest["held"]]


def earlier(names, brain, roots):
    """[(package, its release)] of `<package>@<version>`: an earlier release under the version after the one in force, since versions
    only go up. A package after those it uses, each made against the others named here as they will be."""
    files, folders = {}, read.from_disk(*roots)
    for package, _, version in (name.partition("@") for name in names):
        if package.lower() in files:
            raise read.Refused("%s is named twice: one version comes back" % package)
        record = in_force.in_force(brain, package)
        if not version:
            raise read.Refused("name the version to go back to: %s@<version>; %s is in force" % (package, record["version"]))
        held = in_force.files_of(brain, "%s@%s" % (record["package"], version))
        files[package.lower()] = with_version(in_force.written_files(held), next_patch(record["version"]))
    reach = in_force.used_as_in_force(brain, lambda name: files.get(name) or folders(name), files)
    uses = {name: {used.lower() for used in read.package_line(name, held).get("uses") or {}} for name, held in files.items()}
    return [(name, release.compile_package(reach, name, lambda: checks.provider_of(brain, reach))) for name in by_use(uses)]


def by_use(uses):
    """The names, each after the ones it uses. A package that is used but not named is left to the brain, which knows whether it
    has it. Packages that use each other in a circle are refused."""
    left, out = sorted(uses), []
    while left:
        ready = next((name for name in left if not uses[name] & set(left) - {name}), None)
        if ready is None:
            raise read.Refused("these packages use each other in a circle: " + ", ".join(left))
        out.append(ready)
        left.remove(ready)
    return out
