"""A record the package brings (Seeded), and one thing it asks of the core (Declaration)."""
import ast
import json
import re

from pkg.read import BASE, Refused, assigned_name, body_lines, literal, seeded_literal
from .grant import read_grants, set_once
from .names import collection_ref, hyphenated, layer_of_package, setup_key, setup_version
from .page import view_words_on
from .part import add, named_in, seed
from .screen import tree_ok
from .type import type_body

DECLARATION_KEY = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*(:[^\s]{1,200}|:[A-Z]{3,7} /[^\s]{0,199})?$")   # core.depth, account.new:meetings,


def read_seeded_class(classdef, word, package, where):
    """`class OurWords(Seeded): kind = ViewWords; inside = OurCollection; body = {...}`: one record the package seeds, of a Type it
    declares or uses, filed in one of its own Collections and granted to no one else, so only who may see that Collection sees it
    (core/sql/access/who-sees.sql: sight passes through filing). body is a literal dict of that Type's fields; release/release.py checks
    them. Its key is record:<folder>/<class name, hyphenated>. public = True (never with once): that one record is seen by
    everyone (see ["all"]), as a page web.host serves to anyone; the access plan says it per record."""
    spec = {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name in ("kind", "inside"):
            if not isinstance(line.value, ast.Name):
                raise Refused("%s: Seeded %s: %s names a class" % (where, classdef.name, name))
            spec[name] = line.value.id
        elif name == "body":
            spec[name] = seeded_literal(line.value, package, where)
            if not isinstance(spec[name], dict) or not spec[name]:
                raise Refused("%s: Seeded %s: body is a dict of the Type's fields" % (where, classdef.name))
        elif name == "once":
            if literal(line.value, where) is not True:
                raise Refused("%s: Seeded %s: once = True or absent" % (where, classdef.name))
            spec[name] = True
        elif name == "owns":
            spec[name] = literal(line.value, where)
        elif name == "public":
            if literal(line.value, where) is not True:
                raise Refused("%s: Seeded %s: public = True or absent" % (where, classdef.name))
            set_once(spec, name, True, where)
        elif name == "grants":
            (older, value), = read_grants(line.value, "Seeded", where)
            set_once(spec, older, value, where)
        else:
            raise Refused("%s: a Seeded holds kind, inside, body, once, owns, public and grants" % where)
    if spec.get("public") and spec.get("once"):     # public: the package keeps the record as it ships it, so every install
        raise Refused("%s: Seeded %s: public = True only without once: a record everyone sees is the package's, written by "
                      "every install, never one a person then steers" % (where, classdef.name))
    if "owns" in spec:
        owns = spec["owns"]
        if not spec.get("once") or not isinstance(owns, list) or not owns or not all(isinstance(f, str) and f in spec.get("body", {}) for f in owns):
            raise Refused('%s: Seeded %s: owns = ["<a field of its body>", ...], only with once = True: the fields the package '
                          'keeps writing after the first install' % (where, classdef.name))
    if set(spec) - {"once", "owns", "public"} != {"kind", "inside", "body"}:
        raise Refused("%s: Seeded %s needs kind, inside and body" % (where, classdef.name))
    package.seeded[classdef.name] = spec


def read_declaration_class(classdef, word, package, where):
    """`class Depth(Declaration): key = "core.depth"; value = 1`: one key the package declares to the core, which the core
    reads from the Setup landed on "all". A key is the package's alone: the core refuses a landing that declares a key
    another landed Setup holds."""
    spec = {}
    for line in body_lines(classdef):
        name = assigned_name(line)
        if name not in ("key", "value"):
            raise Refused("%s: a Declaration holds key and value" % where)
        spec[name] = literal(line.value, where)
    if set(spec) != {"key", "value"}:
        raise Refused("%s: Declaration %s needs key and value" % (where, classdef.name))
    if not isinstance(spec["key"], str) or not DECLARATION_KEY.match(spec["key"]):
        raise Refused("%s: a declaration key is dotted lowercase words, then optionally :<name> or :<METHOD> <path>" % where)
    if any(d["key"] == spec["key"] for d in package.declarations.values()):
        raise Refused("%s: %s is declared twice" % (where, spec["key"]))
    package.declarations[classdef.name] = spec


def public_of(parts):
    """the keys of the seeded records (records/) the release grants "all" to see (Seeded public = True), sorted"""
    return sorted(json.loads(c)["key"] for p, c in parts.items() if p.startswith("records/") and p.endswith(".seed.json")
                  and "all" in (json.loads(c).get("see") or []))


# what a ViewWords may say (Packages' must 4): page overrides words and the Waits only / not_on, never a component, a field or a
# fact kind; layers name their own fact kinds (facts), so the Shell has none of its own (Packages' must 1)
VIEW_WORDS_PAGE = {"frame", "sections"}                       # frame props, and overrides of the page's sections by their title
VIEW_WORDS_FRAME = {"chip_on", "chip_words"}                   # who the state chip waits on, and its words
VIEW_WORDS_SECTION = {"title", "line", "waits"}                 # a section's title, a line of words under it, its waits' props
VIEW_WORDS_WAITS = {"only", "not_on", "words", "empty"}         # whose waits it lists, and its words
VIEW_WORDS_BLOCK = {"shape", "words", "facts", "blocks", "labels", "shares", "by",   # one block on top of a role's page (the Shell's Layer)
                    "follow", "follows", "from", "pick", "lead", "closed_too"}
# the Shell's generic shapes, and the slots each reads, every slot named a fact kind by the block (facts): the Shell knows none
VIEW_WORDS_SHAPES = {
    "checks": {"items", "marks", "seen", "state"},   # items {id, check, owner, source}; a mark {<items kind>: id, <by>: owner}; seen: the reader's press; state: the newest {stage|state|text} (or, shared, {on, <items kind>, state})
    "list": {"items", "closed"},            # items {id, what|text|label, url?, blocks?}; closed {id|wait|<items kind>: id, option?}
    "band": {"top", "rest"},                # top: one {what, on, since, blocks?}; rest: more of them, the oldest first
    "text": {"text"},                        # the newest one's text
    "queue": {"items", "closed"},           # items {<follow field>: a record's id, <its fact field>: a fact's id, rank, why}: that fact, read on its record
    "owners": {"items", "marks", "reviews"},   # items {id, check, owner: [ids]}: a row per owner, its items, its co items, its reviews {who, work, state}
}
VIEW_WORDS_FOLLOW = re.compile(r"^[a-z][a-z0-9_]{0,39}(\.[a-z][a-z0-9_]{0,39})?$")
# a slot's sources, split on |, read in order: a fact kind (all its facts, newest first) or kind.key (that key of the newest such fact)
VIEW_WORDS_SLOT = re.compile(r"^[a-z][a-z_]{0,39}(\.[a-z][a-z_]{0,39})?(\|[a-z][a-z_]{0,39}(\.[a-z][a-z_]{0,39})?){0,3}$")
VIEW_WORDS_FIELD = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def check_view_words(body, where):
    """a seeded ViewWords record (Base's Type): words a group's own space draws a Type with. Every key is checked here, so a word
    the Shell would not read, or an override of a component, a field or a fact kind, is refused at compile, never ignored"""
    def short(v, n=200):
        return isinstance(v, str) and len(v) <= n
    def refuse(what):
        raise Refused("%s: a ViewWords %s" % (where, what))
    if "package" in body or "layer" in body:
        refuse("names no package or layer: pkg writes them")
    if not short(body.get("role", ""), 64):
        refuse("role is the name of one field")
    tree, page, layers = body.get("tree", {}), body.get("page", {}), body.get("layers", {})
    if not tree_ok(tree, words=True):
        refuse("tree holds an Entry view.tree's words (words/screen.py tree_ok), never link, role, sub, wait or answer")
    if not isinstance(page, dict) or not set(page) <= VIEW_WORDS_PAGE:
        refuse("page holds frame and sections only")
    frame, sections = page.get("frame", {}), page.get("sections", {})
    if not isinstance(frame, dict) or not set(frame) <= VIEW_WORDS_FRAME or not all(short(v) for v in frame.values()):
        refuse("page.frame overrides only %s, each a short text" % ", ".join(sorted(VIEW_WORDS_FRAME)))
    if not isinstance(sections, dict):
        refuse("page.sections is {title: override}")
    for title, sec in sections.items():
        if not short(title, 80) or not isinstance(sec, dict) or not set(sec) <= VIEW_WORDS_SECTION:
            refuse("section %r overrides only its title, a line under it and its waits" % title)
        if not all(short(sec[k]) for k in ("title", "line") if k in sec):
            refuse("section %r: title and line are short texts" % title)
        w = sec.get("waits", {})
        if not isinstance(w, dict) or not set(w) <= VIEW_WORDS_WAITS or not all(short(v) for v in w.values()):
            refuse("section %r: waits overrides only %s, each a short text" % (title, ", ".join(sorted(VIEW_WORDS_WAITS))))
    if not isinstance(layers, dict):
        refuse("layers is {role: [block, ...]}")
    for role, blocks in layers.items():
        blocks = [blocks] if isinstance(blocks, dict) else blocks
        if not short(role, 64) or not isinstance(blocks, list) or not 0 < len(blocks) <= 6:
            refuse("layer %r is a block or a list of at most six" % role)
        for lay in blocks:
            if not isinstance(lay, dict) or not set(lay) <= VIEW_WORDS_BLOCK or lay.get("shape") not in VIEW_WORDS_SHAPES:
                refuse("layer %r: a block holds %s, its shape one of %s" % (role, ", ".join(sorted(VIEW_WORDS_BLOCK)), ", ".join(sorted(VIEW_WORDS_SHAPES))))
            slots = VIEW_WORDS_SHAPES[lay["shape"]]
            facts = lay.get("facts")
            if not isinstance(facts, dict) or not facts or not set(facts) <= slots or not all(isinstance(k, str) and VIEW_WORDS_SLOT.match(k) for k in facts.values()):
                refuse("layer %r: a %s block's facts is {%s: a fact kind}" % (role, lay["shape"], "|".join(sorted(slots))))
            if not all(short(lay[k], 400) for k in ("words", "blocks", "labels") if k in lay) or lay.get("shares", "on") != "on":
                refuse("layer %r: words, blocks and labels are short texts, shares is on" % role)
            if "by" in lay and not (isinstance(lay["by"], str) and VIEW_WORDS_FIELD.match(lay["by"])):
                refuse("layer %r: by names the field of a mark that says whose it is" % role)
            if "shares" in lay and lay["shape"] != "checks" or "by" in lay and lay["shape"] not in ("checks", "owners") or ("blocks" in lay or "labels" in lay or "lead" in lay or "closed_too" in lay) and lay["shape"] != "list":
                refuse("layer %r: shares is a checks block's, by a checks or owners block's, blocks, labels, lead and closed_too a list's" % role)
            if "follow" in lay and not (lay["shape"] in ("queue", "owners") and isinstance(lay["follow"], str) and VIEW_WORDS_FOLLOW.match(lay["follow"])):
                refuse("layer %r: follow is a queue or owners block's: the field that holds a record's id, then .the field that names its fact" % role)
            if ("follows" in lay or "from" in lay) and "follow" not in lay or "follows" in lay and not (isinstance(lay["follows"], str) and VIEW_WORDS_SLOT.match(lay["follows"]) and "." not in lay["follows"]):
                refuse("layer %r: follows (the fact kinds read on the records followed) and from go with follow" % role)
            if "from" in lay and not (isinstance(lay["from"], str) and VIEW_WORDS_FIELD.match(lay["from"])) or "lead" in lay and not (isinstance(lay["lead"], str) and VIEW_WORDS_FIELD.match(lay["lead"])):
                refuse("layer %r: from and lead each name one field" % role)
            if "pick" in lay and not (lay["shape"] == "queue" and lay["pick"] in ("first", "rest", "answered")) or lay.get("closed_too", "on") != "on":
                refuse("layer %r: pick is a queue's: first, rest or answered; closed_too is on" % role)


def add_seeded(packages, package, parts):
    """the records the package seeds (Seeded): each of a Type with records, its fields that Type's, filed in one of the
    package's own Collections and granted to no one, so only who may see that Collection sees it; but one with public = True,
    seen by "all" (that record only, never its Collection: a Collection's readers never name "all")"""
    drawn = {}
    for path, where in package.text_files:
        if path not in package.files:
            raise Refused("%s: text_file %s: the release carries no such file (list it in Package(files=...))" % (where, path))
    for name, spec in package.seeded.items():
        where = "%s.%s" % (package.dir, name)
        found = packages.find(package, spec["kind"])
        if found.what != "type" or found.spec.meta.get("abstract"):
            raise Refused("%s: kind = %s, which is no Type with records" % (where, spec["kind"]))
        body = dict(spec["body"])
        if found.name == "ViewWords":
            check_view_words(body, where)
            body["on"] = view_words_on(packages, package, body.get("on"), where)
            body["package"], body["layer"] = package.line["name"], layer_of_package(packages, package)
            if body["on"] in drawn:   # the Shell merges by layer, then package: one package's two for one Type would have no order
                raise Refused("%s: a second ViewWords on %s (%s has it): a package seeds one per Type" % (where, body["on"], drawn[body["on"]]))
            drawn[body["on"]] = name
        fields = type_body(packages, found.spec, found.package)["fields"]
        unknown = sorted(set(body) - set(fields))
        if unknown or "kind" in body:
            raise Refused("%s: %s has no field %s" % (where, found.name, ", ".join(unknown or ["kind"])))
        missing = sorted(k for k, f in fields.items() if f.get("required") and k not in body)
        if missing:
            raise Refused("%s: %s needs %s" % (where, found.name, ", ".join(missing)))
        word = (package.vocab.get(spec["inside"]) or (None,))[0]
        if word != "Collection" or package.dir == BASE:
            raise Refused("%s: inside = %s, which is no Collection of this package's own" % (where, spec["inside"]))
        if spec.get("public") and spec.get("once"):     # load refuses it too: a public record is the package's, every install
            raise Refused("%s: public = True only without once" % where)
        add(parts, "records/%s.json" % hyphenated(name), dict({"kind": found.name}, **body),
            dict(seed("record:%s/%s" % (package.dir, hyphenated(name)), 39, see=("all",) if spec.get("public") else (),
                      inside=[collection_ref(packages, package, spec["inside"])]),
                 **({"once": True} if spec.get("once") else {}), **({"owns": spec["owns"]} if spec.get("owns") else {})))


def add_declarations(package, parts, declared, holds):
    """what the package declares to the core and the records it holds. Each declaration is a GlobalDeclaration filed in
    this version's Setup, at a key of this version (so a newer Setup files its own); `holds` goes on the Setup's body: every
    id a declaration names must be in it, and no two landed Setups hold one id. A package with either gets a Setup even when
    it offers no tool or kind."""
    if not declared and not holds:
        return
    if "setup.json" in parts:
        setup = json.loads(parts["setup.json"])
    else:
        setup = {"kind": "Setup", "name": package.line["name"], "version": setup_version(package)}
    holds = list(holds) + named_in(declared)                 # every id a declaration names is held (core row 5: landing refuses one that is not)
    if holds:
        setup["holds"] = sorted(set(holds))
    add(parts, "setup.json", setup, seed(setup_key(package), 35))
    inside = ["@seed:" + setup_key(package)]
    for key in sorted(declared):
        add(parts, "declarations/%s.json" % key.replace("/", "_"), {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1",
            "key": key, "value": declared[key]},
            seed("declaration:%s/%s/%s" % (package.dir, package.line["version"], key), 42, inside=inside))
