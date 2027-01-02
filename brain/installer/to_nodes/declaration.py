"""What a Package tells the core of itself, each by a key: `declaration` of shared/contracts/package."""
from installer.to_nodes.check import refuse_misfit, refuse_strange_search
from installer.to_nodes.flow import tools_of
from installer.to_nodes.kind import whole
from installer.to_nodes.names import SETUP, node
from installer.to_nodes.step import Language


def declaration_nodes(names):
    own, out = names.marks_of(names.package), []
    for word, key, value in declared(names):
        refuse_misfit("package", "declaration", {key: value}, word)
        others = sorted(named_in(key, value) - own)
        if others: word.refuse("%s is not of this Package, and a Declaration speaks only for its own" % ", ".join(others))
        # The Brain looks which words stand in it. Of these two it does not look what the words say, and whoever reads them later would only find nothing there
        if key.startswith("waiting:"): refuse_strange_search(value["where"], word)
        if key.startswith("work:"): refuse_misfit("jobs", "work", value, word)
        if key.startswith(("waiting:", "work:")): refuse_what_nobody_has(value, names, word)
        out.append(declaration(key, value, names))
    return out


def declared(names):
    """[(word, key, value)]"""
    out = []
    for word in names.package.of("Declaration"):
        key, value = word.said.get("key"), word.said.get("value")
        if not isinstance(key, str) or value is None: word.refuse("a Declaration says key and value")
        out.append((word, key, Language(names).value(value, word.where)))
    return out


def declaration(key, value, names):
    return node("declaration:%s/%s" % (names.package.short, key), {"kind": "GlobalDeclaration", "key": key, "value": value}, inside=[SETUP])


# ---- Is what it names there

def named_in(key, value):
    """who gets something by it, and as whom it is done"""
    if key.startswith("account.new:"): return set(value.get("in", ()))
    if key.startswith(("account.grant:", "account.first_grant")): return {value[one] for one in ("automation", "writers") if isinstance(value.get(one), str)}
    return set()


def refuse_what_nobody_has(says, names, word):
    """a list of what waits, or of work for an agent: its Kinds, their fields, the stages of a job, its Tools"""
    fields = fields_there(says["kind"], [], names, word)
    if "waits" not in says: return
    waits, asked, said, model, once, listens = says["waits"], says["asked"], says.get("said", {}), says.get("model", {}), says.get("once", {}), says.get("listens", {})
    fields_there(says["kind"], [waits["field"], asked["field"]], names, word)
    fields_there(asked["kind"], [says["title"], says["how"], says.get("most_cents"), says.get("search"), says.get("changes_it"), said.get("needed"), once.get("site"), once.get("questions"),
                                 *model.values(), listens.get("live")], names, word)
    if said: fields_there(said["kind"], [said["asked"], said["allowed"], listens.get("live")], names, word)
    if not whole(names.kind_called(asked["kind"]), names, word.where).word.meta.get("stays"):
        word.refuse("what was asked for could be changed after the yes: the Kind %s does not say stays" % asked["kind"])
    stages = {waits["value"], *waits["ends"]}
    never = sorted(stages - set(fields[waits["field"]].get("values", stages)))
    if never: word.refuse("%s of a %s is never %s" % (waits["field"], says["kind"], ", ".join(never)))
    writes = {one["tool"] for one in (*(listens.get(part) for part in ("people", "about", "named", "recap")), *listens.get("answers", {}).values()) if one}
    nobodys = sorted({*says["tools"].values(), *writes} - tools_of(names))
    if nobodys: word.refuse("nobody brings the Tool %s" % ", ".join(nobodys))


def fields_there(kind, named, names, word):
    """the fields of this Kind, all of `named` among them. What is no text there names no field of it: nothing, or a place on another Node"""
    known = names.kind_called(kind)
    if not known: word.refuse("neither this Package nor one it uses has the Kind %s" % kind)
    fields = whole(known, names, word.where).fields
    lost = sorted({one for one in named if isinstance(one, str)} - set(fields))
    if lost: word.refuse("%s has no field %s" % (kind, ", ".join(lost)))
    return fields
