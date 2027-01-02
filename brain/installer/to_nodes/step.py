"""What a Package says, in the language of the core (shared/contracts/language): a value, a condition, a Step. The names in it are looked up,
the short forms are written out, and whether it can run is asked of the core itself (check.py)."""
from installer import Refused
from installer.read.values import Call, Filled, Name, Path, joined
from installer.to_nodes.link import ends_of
from installer.to_nodes.names import snake
from installer.to_nodes.setting import key_of

FIRST_WORDS = {"arg": "inputs", "it": "record"}            # how a Package says it: how the core does
OF_LINKS = ("link", "unlink", "walk")                      # in these Steps `kind` is a link, elsewhere a Kind
CONDITIONS = ("that", "when", "where")


def refuse(why, at): raise Refused("miswritten", why, at)


def path_of(said):
    """arg.title as "inputs.title". `it` alone is the Node, as `node` is"""
    first, *rest = said.parts
    return "node" if first == "it" and not rest else ".".join([FIRST_WORDS.get(first, first), *rest])


class Language:
    def __init__(self, names, numbers=frozenset()):
        """`numbers`: the inputs of a Tool that are numbers"""
        self.names, self.numbers = names, numbers

    # ---- A value

    def value(self, said, at):
        if isinstance(said, list): return [self.value(one, at) for one in said]
        if isinstance(said, dict): return {name: self.field(name, one, at) for name, one in said.items()}
        if isinstance(said, Path): return {"op": "get", "args": [path_of(said)]}
        if isinstance(said, Name): return self.named(said, at)
        if isinstance(said, Call): return self.called(said)
        if isinstance(said, Filled): refuse("%s is a place to fill, and only in Steps" % said.name, at)
        return said

    def field(self, name, said, at):
        """`that`, `when` and `where` hold a condition, wherever they stand"""
        return self.condition(said, at) if name in CONDITIONS else self.value(said, at)

    def named(self, said, at):
        """a word of a Package, as what it stands for where a value stands"""
        word = self.names.word(said, at)
        if said.member: return self.member(word, said, at)
        if word.word == "Kind": return word.name
        if word.word == "NodeFact": return snake(word.name)
        if word.word == "Link": return self.one_link(said, at)
        if word.word == "Connection": return word.said.get("name")
        return self.names.mark(said, at)

    def member(self, word, said, at):
        """News.events, what a Connection tells; Book.stage, the name of a field; Book.author, the name of a link"""
        if word.word == "Connection" and said.member == "events": return word.said.get("events") or []
        if word.word != "Kind": refuse("%s.%s says nothing here" % (said.name, said.member), at)
        of = word.own.get(said.member)
        return self.one_link(said, at) if isinstance(of, Call) and of.word in ("Relation", "Reverse") else said.member

    def one_link(self, said, at):
        links = ends_of(said, self.names, at).links
        if len(links) > 1: refuse("%s is made of several links, and here stands one" % said.name, at)
        return links[0]

    def called(self, said):
        short = SHORT.get(said.word)
        if short: return short(self, said)
        if said.word.startswith("do.") or said.word in ONLY_THERE: refuse("%s(..) does not stand here" % said.word, said.where)
        if said.named: refuse("%s(..) takes its values in order, without names" % said.word, said.where)
        return {"op": said.word, "args": self.value(said.given, said.where)}

    # ---- A condition

    def condition(self, said, at):
        """[a, b]: all of them"""
        if isinstance(said, list): return {"all": [self.condition(one, at) for one in said]}
        if isinstance(said, dict) and set(said) in ({"all"}, {"any"}): return {word: [self.condition(one, at) for one in ones] for word, ones in said.items()}
        return self.value(said, at)

    # ---- A Step

    def steps(self, said, at, maybe=frozenset()):
        """`maybe`: the inputs of a Tool that may be left out"""
        if not isinstance(said, list) or not said: refuse("steps = [do.<step>(..), ..]", at)
        return [step for one in said for step in self.step(one, at, maybe)]

    def step(self, said, at, maybe=frozenset()):
        """a list, because a Link that is made of several of the core's own is written once for each"""
        if not isinstance(said, Call) or not said.word.startswith("do."): refuse("a Step is do.<step>(..)", at)
        op, named = said.word[3:], dict(said.named)
        if said.given:
            if op not in OF_LINKS or len(said.given) != 1 or "kind" in named: refuse("do.%s(..) takes its values by name" % op, said.where)
            named["kind"] = said.given[0]
        ends = ends_of(named.pop("kind"), self.names, said.where) if op in OF_LINKS and "kind" in named else None
        out = {"op": op, **{name: self.each(one, said.where) if name == "each" else self.field(name, one, said.where) for name, one in named.items()}}
        if ends is None: return [out]
        if op in ("link", "unlink"): self.ends(out, ends, maybe)
        elif ends.way: out.setdefault("way", ends.way)
        return [{"op": op, "kind": link, **{name: one for name, one in out.items() if name != "op"}} for link in ends.links]

    def ends(self, out, ends, maybe):
        """The two ends of a link. An end that nobody filled in is no link, and no mistake: the step is done for none. A list that cannot be worked
        out would be refused, so it is asked first whether the end is there; `compact` takes out one that is null"""
        if ends.way == "in": out["src"], out["dst"] = out.get("dst"), out.get("src")
        for end in ("src", "dst"):
            input_ = (out.get(end) or {}).get("args") if isinstance(out.get(end), dict) and out[end].get("op") == "get" else None
            if input_ and input_[0].startswith("inputs.") and input_[0][7:] in maybe and "each" not in out:
                out["each"], out[end] = {"list": {"op": "compact", "args": [{"op": "if", "args": [{"op": "exists", "args": [out[end]]}, [out[end]], []]}]}}, {"op": "get", "args": ["each.item"]}

    def each(self, said, at):
        if isinstance(said, dict) and set(said) <= {"linked", "list"}: return self.value(said, at)
        if not (isinstance(said, Call) and said.word == "linked"): return {"list": self.value(said, at)}
        if len(said.given) != 2: refuse("linked(<a Node>, <a Relation or a Link>, way=.., kind=.., where=..)", said.where)
        ends = ends_of(said.given[1], self.names, said.where)
        if len(ends.links) > 1: refuse("each goes over one link", said.where)
        more = {name: self.field(name, one, at) for name, one in said.named.items()}
        return {"linked": {"node": self.value(said.given[0], at), "link": ends.links[0], **{"way": ends.way or "out", **({"kind": ends.kind} if ends.kind else {}), **more}}}


# ---- The short forms, each written out

def _own_identity(language, said): return language.names.runs_as


def _own(language, said):
    """Everybody's own of one Collection: without `of` that of the Group who calls works in, with it that of this person alone"""
    word = language.names.word(said.given[0], said.where) if len(said.given) == 1 and isinstance(said.given[0], Name) else None
    if word is None or word.word != "Collection": refuse("own(<a Collection with each = True>, of=.., grant=..)", said.where)
    if not word.said.get("each"): refuse("%s is not made with each = True, so nobody has their own" % word.name, said.where)
    return {"own": language.names.mark(said.given[0], said.where), **language.value(said.named, said.where)}


def _keyed(language, said):
    """The same values are the same name. Of inputs alone the core makes it; with a text among them it is written out, and begins with the Package, so that two
    Packages never mean one Node. What a Step of the same call makes has no id yet: a name made of it would be the same each time"""
    if not said.given or said.named or any(isinstance(one, dict) or isinstance(one, Path) and one.parts[0] == "steps" for one in said.given):
        refuse('keyed(arg.<input>, "<a text>", ..), and nothing that a Step of the same call makes', said.where)
    if all(isinstance(one, Path) and len(one.parts) == 2 and one.parts[0] == "arg" for one in said.given): return {"inputs": [one.parts[1] for one in said.given]}
    parts = [Call("to_text", [one], where=said.where) if isinstance(one, Path) and one.parts[1] in language.numbers else one for one in said.given]
    return _text(language, Call("concat", [language.names.package.short, *(part for one in parts for part in (":", one))], where=said.where))


def _setting(language, said):
    if len(said.given) != 1 or said.named: refuse("setting(<a Setting>)", said.where)
    return {"op": "setting", "args": [key_of(said.given[0], language.names, said.where)]}


SHORT = {"own_identity": _own_identity, "own": _own, "keyed": _keyed, "setting": _setting, "concat": lambda language, said: _text(language, said)}
ONLY_THERE = {"linked", "create_on", "change_on", "fact_on", "end_on", "every", "daily", "each", "Field",
              "Ref", "Relation", "Reverse", "Param", "Stage", "Move"}


def _text(language, said):
    """a text put together; at once, when all of it turns out to be known"""
    parts = joined(language.value(said.given, said.where))
    return {"op": "concat", "args": parts.given} if isinstance(parts, Call) else parts
