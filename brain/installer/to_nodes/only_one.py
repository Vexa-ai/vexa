"""What only one may have, among all that are in force together: a name, a number, a key. The Brain refuses the second. Here both are known by their lines."""
from itertools import combinations_with_replacement

from installer.to_nodes.declaration import declared
from installer.to_nodes.flow import tools_by_moves
from installer.to_nodes.link import names_of
from installer.to_nodes.names import snake


def refuse_second(packages):
    """`packages`: the Names of each Package of the request, and of those they stand on"""
    had = {}
    for names in packages:
        for what, word in held_by(names):
            package, first = had.setdefault(what, (names.package.name, word))
            if first is not word: word.refuse("the %s %s of %s is that of %s in %s already, %s" % (*what, names.package.name, first.name, package, first.where))
    refuse_works_that_disagree([one for names in packages for one in declared(names) if one[1].startswith("work:")])


def held_by(names):
    """[((what, which), word)]"""
    for word in names.package.words.values():
        said = word.said
        if word.word == "Kind":
            yield ("Kind", word.name), word
            for tool in tools_by_moves(names.word(said["flow"], word.where, "Flow")) if said.get("flow") is not None else (): yield ("Tool", tool), word
        if word.word == "Tool": yield ("Tool", snake(word.name)), word
        if word.word == "Automation": yield ("Automation", "«%s»" % word.text), word
        if word.word in ("Collection", "Group"): yield ("name", names.node_name(names.name_of(word), word.where)), word
        if word.word == "Link" and "code" in said: yield from ((("code", said["code"]), word), (("Link", names_of(word)[0]), word))
        if word.word == "Declaration": yield ("key", said.get("key")), word
        if word.word == "Files": yield ("key", "web.shell"), word
        if word.word == "Connection":
            yield ("Connection", said.get("name")), word
            provider = (said.get("credential") or {}).get("provider")
            if provider: yield ("provider", provider), word


def refuse_works_that_disagree(works):
    """A Node waits before anybody looks which sort of job it is, so all jobs of one Kind wait at the same stage, and name in the same way what was asked for and what its person said"""
    for (one, _, says), (other, _, too) in combinations_with_replacement(works, 2):
        if says["kind"] != too["kind"]: continue
        if same_for_all(says) != same_for_all(too): other.refuse("jobs of the Kind %s wait or are asked for otherwise in %s, %s" % (says["kind"], one.name, one.where))


def same_for_all(says): return says["waits"]["field"], says["waits"]["value"], set(says["waits"]["ends"]), says["asked"], says.get("said")
