"""Install, update, go back, remove: from what a person named to the Packages of the one request the Brain is asked with.

A Package can only be read beside those it stands on, so the Brain is asked first what is in force. Those are read from the files it keeps,
word for word, and never from a folder that happens to lie near: what is installed must fit what is there."""
from dataclasses import replace

from installer import Refused
from installer.pages.package import drawn
from installer.read.folder import files_of
from installer.read.package import head_of, read
from installer.read.source import lies_in, next_version, numbers
from installer.send.brain import in_force
from installer.send.bundle import go_back, put_in, take_out
from installer.send.order import all_under, by_use
from installer.to_nodes.names import Names
from installer.to_nodes.only_one import refuse_second
from installer.to_nodes.package import to_nodes


def installs(folders, brain, key, group="all", used=()):
    """The Packages of the request. Without a Brain, those they stand on are read from the folders `used`"""
    heads = {}
    for folder in folders:
        head = head_of(files_of(folder))
        if head["name"] in heads: raise Refused("miswritten", "%s is named twice" % head["name"], folder)
        heads[head["name"]] = (head, folder)
    uses = {name: list(head["uses"]) for name, (head, _) in heads.items()}
    there = in_force(set(uses).union(*uses.values()), brain, key, group) if brain else {}
    known = kept_by_the_brain(there, heads) if brain else from_folders(used, heads)
    uses.update({name: list(package.uses) for name, package in known.items()})
    packages = []
    for name in by_use({name: uses[name] for name in heads}):
        head, folder = heads[name]
        under = all_under(name, uses)
        package = read(folder, {one: known[one] for one in under if one in known})
        package = known[name] = replace(package, version=number_for(package, there.get(name)))
        for one, said in package.uses.items():
            if not lies_in(known[one].version, said): raise Refused("missing", "%s uses %s %s, and there is %s" % (name, one, said, known[one].version), "package.py")
        if group != "all": refuse_for_everyone(package)
        packages.append(put_in(package, nodes_of(package, {one: known[one] for one in under})))
    refuse_second([Names(package, {one: known[one] for one in all_under(name, uses)}) for name, package in known.items()])
    return packages


def refuse_for_everyone(package):
    """at one Group a Package brings nothing that counts for all"""
    for word in package.of("Connection", "Declaration", "Files", "Link"):
        if word.word != "Link" or "code" in word.said: word.refuse("a %s counts for everyone, so this Package is installed for everyone and not at one Group" % word.word)


def nodes_of(package, used=None):
    """All that a Package brings. `used`: {name: Package}, those it stands on, and those these stand on"""
    names = Names(package, used or {})
    return to_nodes(names, *drawn(names))


def removes(names):
    """The Brain says what stands on them, and what people wrote with them: nothing is asked before"""
    return [take_out(name) for name in dict.fromkeys(names)]


def backs(name, version, brain, key, group="all"):
    """The earlier version, under the next number: so whoever has the Package sees that something came. The Brain kept that version and puts it in as it was: nothing is read or worked
    out anew here"""
    there = in_force([name], brain, key, group).get(name)
    if there is None: raise Refused("missing", "%s was never installed here" % name)
    if there["version"] == version and not there["gone"]: raise Refused("miswritten", "%s %s is in force" % (name, version))
    return [go_back(name, next_version(last_number(there)), version)]


# ---- Those they stand on

def kept_by_the_brain(there, heads):
    """{name: Package}, from the files of what is in force. Those that come now are read from their folders; one that only the move of an older Brain brought has none"""
    kept = {name: one for name, one in there.items() if name not in heads and not one["gone"] and "files" in one}
    return read_in_order({name: (one["files"], one["version"]) for name, one in kept.items()}, {name: list(one["uses"]) for name, one in kept.items()})


def from_folders(folders, heads):
    found = {head["name"]: (folder, head) for folder in folders for head in [head_of(files_of(folder))] if head["name"] not in heads}
    return read_in_order({name: (folder, head["version"]) for name, (folder, head) in found.items()}, {name: list(head["uses"]) for name, (_, head) in found.items()})


def read_in_order(sources, uses):
    """`sources`: {name: (a folder or the files, its version)}. One that stands on what is not here is left out: whoever needs it is told"""
    known = {}
    for name in by_use(uses):
        if not set(uses[name]) <= set(known): continue
        source, version = sources[name]
        known[name] = replace(read(source, {one: known[one] for one in all_under(name, uses)}), version=version)
    return known


# ---- Its number

def last_number(there):
    """the highest one this Group ever had, or stands under now"""
    return max(there["version"], there.get("last", there["version"]), key=numbers)


def number_for(package, there):
    """The number in package.py when it is above the last one here. When it is not: that last one if these are the same files by the same installer,
    else the next. So an author who forgot to count still gets a version of its own, and installing twice makes none"""
    if there is None: return package.version
    last = last_number(there)
    if numbers(package.version) > numbers(last): return package.version
    same = not there["gone"] and "source" in there and last == there["version"] and all(there["source"][one] == package.source[one] for one in ("files_sha256", "installer"))
    return last if same else next_version(last)
