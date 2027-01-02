"""What somebody may set, and its value until then. The Brain knows it as `<package>.<name>`, in small letters."""
from installer.read.values import Call, Name
from installer.to_nodes.check import refuse_misfit
from installer.to_nodes.names import SETUP, node, snake

BESIDE = ("least", "most", "own_value")


def setting_nodes(names):
    return [node("setting:%s/%s" % (names.package.short, snake(word.name)), body_of(word), inside=[SETUP]) for word in names.package.of("Setting")]


def body_of(word):
    said = word.said
    if not word.text or said.get("usual") is None: word.refuse("a Setting has a text, what it means, and usual, its value until somebody sets it")
    body = {"kind": "Setting", "key": snake(word.name), "type": type_of(word), "usual": said["usual"], "risks": said.get("risks"), "says": word.text,
            **{one: said[one] for one in BESIDE if said.get(one) is not None}}
    refuse_misfit("package", "setting", body, word)
    if body["type"] == "number" and not body.get("least", 0) <= body["usual"] <= body.get("most", body["usual"]): word.refuse("usual lies between least and most")
    return body


def type_of(word):
    """the Brain's name for such a value: core/sql/nodes/settings.sql"""
    usual = word.said["usual"]
    if isinstance(usual, list): return "addresses" if usual and all(isinstance(one, str) and "@" in one for one in usual) else "hosts"
    return next((called for kind, called in ((bool, "yes-no"), (int, "number"), (str, "text")) if isinstance(usual, kind)), "")


def key_of(said, names, at):
    """by which name the Brain knows it"""
    return "%s.%s" % (said.package.lower(), snake(names.word(said, at, "Setting").name))


def refuse_own_value(said, names, at):
    """The clock asks once for all: how often it comes, and which Nodes it looks for. A Group's own value would hold nowhere there"""
    for one in read_in(said):
        word = names.word(one, at, "Setting")
        if word.said.get("own_value"): word.refuse("a clock reads it, for the whole Brain at once, so it has no own_value")


def how_long(said, names, at):
    """what a Kind says of `keep`, with the keys of its Settings. What such a one says is deleted for good, so it has a floor, and a person says yes to each change of it"""
    if isinstance(said, dict): return {name: how_long(one, names, at) for name, one in said.items()}
    if not isinstance(said, Call) or said.word != "setting": return said
    if len(said.given) != 1 or said.named or not isinstance(said.given[0], Name): at.refuse("setting(..) names one Setting")
    word = names.word(said.given[0], at.where, "Setting")
    if said.given[0].package != names.package.name: word.refuse("keep names a Setting of its own Package")
    if type_of(word) != "number" or word.said.get("least", 0) < 1: word.refuse("a Kind keeps by it, so it is a number with a least value, from 1 up")
    if word.said.get("risks") != "deletes": word.refuse('a Kind keeps by it, so risks = "deletes"')
    if word.said.get("own_value"): word.refuse("a Kind keeps by it, and a Kind has one term, so it has no own_value")
    return {"setting": key_of(said.given[0], names, at.where)}


def read_in(said):
    """every Setting that is read in a value"""
    if isinstance(said, Call):
        if said.word == "setting": yield from (one for one in said.given if isinstance(one, Name))
        said = [*said.given, *said.named.values()]
    for one in said.values() if isinstance(said, dict) else said if isinstance(said, (list, tuple)) else (): yield from read_in(one)
