"""Many Nodes out of one indented text: each line is one, and what stands further in is tied to the line it stands under.

    Northern Europe
      Finland [FI] = Suomi, Finnland | flag-fi        name [key] = its other names | its icon
    Founded [founded]: the year they began          name [key]: a text, and then nothing else

By its key a line is the same Node in the next version, whatever it is called by then, and what others tied to it stays tied. Without a key it goes by its name."""
import re

from installer.read.values import Call, Name, Path
from installer.to_nodes.kind import whole
from installer.to_nodes.link import OF_THE_BRAIN, ends_of
from installer.to_nodes.names import SETUP, hyphenated, node
from installer.to_nodes.step import Language

LINE = re.compile(r"(?P<deep>(?:  )*)(?P<name>[^\s\[\]=|][^\[\]=|]*?)(?: \[(?P<key>[^\[\]=]+)\](?:: (?P<text>\S.*))?)?(?: = (?P<also>[^\s|][^|]*?))?(?: \| (?P<icon>\S.*))?")


def outline_nodes(names): return [one for word in names.package.of("Outline") for one in nodes_of(word, names)]


def nodes_of(word, names):
    """They lie in the Package itself, and everybody at its Group sees them. Taken letter by letter: a name in the text is a name, and no mark"""
    lines, bodies = word.said.get("lines"), word.said.get("body")
    if not isinstance(lines, str) or not lines: word.refuse('lines = text_file("<a file of this folder>"), and it is not empty')
    same = isinstance(bodies, dict)
    if not same and not (isinstance(bodies, list) and bodies and all(isinstance(one, dict) for one in bodies)):
        word.refuse('body = {"kind": <a Kind>, "name": each.name}, or a list of them, one for each step further in')
    kinds = [kind_of(body, word, names) for body in ([bodies] if same else bodies)]
    link = under(word, names) if re.search("^ ", lines, re.M) else None
    out, made, above = [], {}, []                                    # above: the names of the lines this one stands under
    for number, text in enumerate(lines.splitlines(), 1):
        found = LINE.fullmatch(text.rstrip())
        deep = len(found["deep"]) // 2 if found else 0
        if not found or deep > len(above): word.refuse("line %d of the text is <name> [<key>] = <other name>, <other name> | <icon>, and at most two spaces further in than the one before" % number)
        if not same and deep >= len(bodies): word.refuse("line %d of the text stands further in than body says" % number)
        at = 0 if same else deep
        name = "outline:%s/%s/%s" % (names.package.short, hyphenated(kinds[at].word.name), as_key(found["key"] or found["name"], number, word))
        if name in made: word.refuse("lines %d and %d of the text have one key: give one of them its own, in [ ]" % (made[name], number))
        made[name], above[deep:] = number, [name]
        said = {"name": found["name"], "key": found["key"], "also": [one.strip() for one in (found["also"] or "").split(",") if one.strip()], "icon": found["icon"], "text": found["text"]}
        links = [(link, "@seed:" + above[-2])] if deep else []
        out.append(node(name, body_of(bodies if same else bodies[deep], said, number, kinds[at], word, names), inside=[SETUP], links=links, literal=True))
    return out


def as_key(said, number, word):
    key = re.sub(r"\W+", "-", said.lower()).strip("-")
    if not key: word.refuse("line %d of the text needs a key of letters or digits, in [ ]" % number)
    return key


def under(word, names):
    """the link from a line to the one it stands under. Not one of the Brain's own: those say who sees what"""
    if word.said.get("under") is None: word.refuse("under = <a Link>, from a line to the one it stands under")
    ends = ends_of(word.said["under"], names, word.where)
    if set(ends.links) & set(OF_THE_BRAIN) or ends.way == "in": word.refuse("under is a Link with a code of its own, from a line to the one it stands under")
    return ends.links[0]


def kind_of(body, word, names):
    """the Kind of these lines, with all that it requires said"""
    if not isinstance(body.get("kind"), Name): word.refuse("body says its Kind")
    one = whole(body["kind"], names, word.where)
    unknown, missing = set(body) - {"kind"} - set(one.fields), {name for name, spec in one.fields.items() if spec.get("required")} - set(body)
    if unknown: word.refuse("a %s has no field %s" % (one.word.name, ", ".join(sorted(unknown))))
    if missing: word.refuse("a %s needs %s" % (one.word.name, ", ".join(sorted(missing))))
    return one


def body_of(body, said, number, one, word, names):
    """each.name, each.key, each.also, each.icon and each.text are what the line says; a line without other names has no such field"""
    out = {}
    for field, value in body.items():
        if isinstance(value, Path):
            if value.parts[0] != "each" or len(value.parts) != 2 or value.parts[1] not in said: word.refuse("of a line one may say each.name, each.key, each.also, each.icon and each.text")
            if value.parts[1] == "key" and not said["key"]: word.refuse("line %d of the text says no key, and body asks for each.key" % number)
            if value.parts[1] == "icon" and not said["icon"]: word.refuse("line %d of the text says no icon after |, and body asks for each.icon" % number)
            if value.parts[1] == "text" and not said["text"]: word.refuse("line %d of the text says nothing after its key, and body asks for each.text" % number)
            value = said[value.parts[1]]
            if value == []: continue
        elif isinstance(value, Call): word.refuse("%s is a text, a number, or what the line says" % field)
        out[field] = Language(names).value(value, word.where)
    return out
