"""One package -> its release: every part the install writes, and a manifest of their hashes.

The idea in one paragraph
-------------------------
words/readers.py reads a package.py into named pieces: Types, Shapes, Base's vocabulary, node facts, tools, views and components. This
module turns them into the JSON the core already understands. A Type is folded along its bases into one Type body, so the core
never learns about inheritance. A View becomes the Type's projection and page. A tool becomes a Tool node in the package's own
Setup. Base also gets its collections and the facts any record may carry; the Shell gets its components. The release ends with
release.json: what is in it, and the sha256 of every part. Any refusal and nothing is produced.

    compile_package(files_of, name) -> {path: bytes}
    files_of(name) -> {path inside the package: bytes}, or None when there is no such package
"""
import json

from pkg import words
from pkg.read import BASE, Refused
from .files import add_files, add_served, icons_of
from .packages import Packages
from .refs import unique_names


def add_base_parts(packages, package, parts):
    """Base only: its collections, and the facts any record may carry, each with who alone may write it"""
    for name, spec in packages.base_vocabulary("Collection").items():
        words.add(parts, "collections/%s.json" % words.hyphenated(name), {"kind": "Collection", "name": spec.get("name") or name, "shape": "Collection/1"},
            words.seed(words.collection_key(package, name), 3, change=(), see=words.SEEN_BY_ALL))
    node_facts = {}
    for name, cls in package.node_facts.items():
        kind = name.lower()
        found = words.Found("shape", package, name, cls)
        node_facts[kind] = {"shape": {"kind": {"values": [kind]}, **words.shape_fields(packages, found)}}
        if cls.meta.get("written_by"):
            node_facts[kind]["written_by"] = cls.meta["written_by"]
    if node_facts:
        parts["facts.json"] = words.dumps(node_facts)


def add_behaviour(packages, package, parts):
    """What a package does by itself: its Connections, Mappings and Automations, the Collections they work in, and the one identity
    they run as. Returns what each is expected to do, for health."""
    runs = words.read_runs(packages, package, parts)
    words.add_collections(packages, package, parts, change=(runs.run_as,) if runs.bodies else ())
    connections, expects = words.add_connections(packages, package, parts, runs)
    mapped = words.add_mappings(packages, package, parts, runs)
    words.guard_behaviour(words.guarded_kinds(packages, package), package, [(k, b) for k, b, _ in runs.bodies], mapped)
    expects += words.add_automations(package, parts, runs)
    words.check_mapped(package, connections, runs)
    return expects


def compile_package(files_of, name, holder=None):
    """holder: an install's reader of the installed view.catalog provider (check_views); None for a compile with no brain"""
    packages = Packages(files_of)
    package = packages.get(name)
    for used in package.line.get("uses") or {}:
        packages.get(used.lower())                     # every package it uses is there, and loads

    words.check_views(packages, package, holder)
    words.check_condition_lists(package)
    parts = {}
    if package.dir == BASE:
        add_base_parts(packages, package, parts)
    types, kinds, flow_tools = words.add_types(packages, package, parts)
    tools, held = words.add_tools(packages, package, parts, kinds, flow_tools)
    expects = add_behaviour(packages, package, parts)
    if package.components:
        parts["contracts/composition.v1/components.json"] = words.dumps(words.components_contract(package.components))   # generated, never edited
    if package.words is not None:
        parts["contracts/words.json"] = words.dumps(package.words)        # generated from the Words declaration, never edited
    shell = package if package.line["name"] == "Shell" else (packages.get("shell") if "Shell" in (package.line.get("uses") or {}) else None)
    icons = icons_of(shell) if shell is not None else None
    if "ui/colors.css" in package.files:
        raise Refused("%s: ui/colors.css is generated from Colors; it is never sent" % package.line["name"])
    if package.colors is not None:
        if package.line["name"] != "Shell":
            raise Refused("%s: only the Shell declares colours; other packages use its tokens" % package.line["name"])
        words.check_colors(package.colors, package.line["name"])
        parts["contracts/colors.json"] = words.dumps(package.colors)       # generated from the Colors declaration, never edited
        parts["ui/colors.css"] = words.colors_css(package.colors).encode()   # generated, served beside shell.css, never edited
    if package is shell and icons:
        parts["contracts/icons.json"] = words.dumps(icons)                 # generated from ui/icons/*.svg, never edited
    words.add_seeded(packages, package, parts)
    contributions = words.add_contributions(packages, package, parts)   # Columns, PagePart: Contribution records filed in the Setup
    add_files(package, parts)
    add_setup(packages, package, parts, shell)
    add_sources(package, parts)
    return manifest(packages, package, parts, icons, types=types, kinds=kinds, tools=tools, held=held,
                    expects=expects, contributions=contributions)


def add_setup(packages, package, parts, shell):
    """The Setup: what the package declares to the core, what it holds, and every key it writes, so the core knows which records
    are this package's."""
    declared = {d["key"]: d["value"] for d in package.declarations.values()}
    holds = words.add_groups(package, parts)
    # a Collection keyed in the key space of one of the package's own Groups is held through that Group, which the Setup holds:
    # listed by itself, a lander who may change the Group but not the Collection
    # is refused the whole landing (core b2_land_decls: "holds …, which the lander may not change")
    own_groups = {words.group_key(package, n) for n in package.groups}
    holds += [words.collection_ref(packages, package, name) for name, (word, spec) in package.vocab.items()
              if word == "Collection" and words.collection_space(packages, package, name) not in own_groups]
    holds += ["@seed:connection:" + json.loads(p)["name"] for path, p in parts.items()
              if path.startswith("connections/") and not path.endswith(".seed.json")]
    if any(path.startswith("automations/") for path in parts):
        holds.append("@seed:" + package.line["identity"] if package.line.get("identity") else "@identity:automations:" + package.dir)
    if package is shell:
        declared["web.shell"] = add_served(parts, package.line.get("serves"))
        holds += sorted(set(declared["web.shell"].values()))
    words.add_declarations(package, parts, declared, holds)
    if package.dir == BASE:
        words.add_link_names(package, parts)
    add_owns(package, parts)


def add_sources(package, parts):
    """package.py and the modules it reads, as they were written."""
    parts["package.py"] = package.source
    for module in sorted(getattr(package, "modules", ())):     # its own modules (sent with package.py): in the release, so
        # Keep declarative modules outside generated folders such as tools/ and automations/.
        path = "src/" + module if "/" in module and not module.startswith("src/") else module
        if path in parts and parts[path] != package.files[module]:
            raise Refused(f"{package.dir}: ambiguous package source {path}")
        parts[path] = package.files[module]


def manifest(packages, package, parts, icons, types, kinds, tools, held, expects, contributions):
    """release.json: what is in the release, and the sha256 of every part."""
    out = {
        "package": package.line["name"],
        "version": package.line["version"],
        "uses": package.line.get("uses") or {},
        "types": [body["name"] for body in types],
        "tools": tools,
        "held": held,
        "held_automations": [],                            # every automation is written; the word stays in the form
        "setup": words.setup_key(package) if "setup.json" in parts else None,
        "node_facts": sorted(json.loads(parts["facts.json"])) if "facts.json" in parts else [],
        "sidebar": words.sidebar(package, types, icons),
        "audience": package.line.get("audience"),
        **({"provides": package.line["provides"]} if package.line.get("provides") else {}),   # the role, kept on its Installed record
        "audiences": words.audiences_of(packages, package),
        "kinds": kinds,
        "connections": sorted(json.loads(p)["name"] for path, p in parts.items() if path.startswith("connections/")
                              and not path.endswith(".seed.json")),
        "automations": sorted(path for path in parts if path.startswith("automations/") and not path.endswith(".seed.json")),
        "expects": expects,
        "flows": sorted(package.flows),
        **({"contributions": contributions} if contributions else {}),   # their keys: a later install ends what it drops
        **({"members": words.members_of(parts)} if words.members_of(parts) else {}),   # [identity key, own Group key]
        **({"rights": words.rights_of(package)} if words.rights_of(package) else {}),   # [own Group key, own Collection key, right]
        **({"public": words.public_of(parts)} if words.public_of(parts) else {}),   # the seeded records everyone sees
        "parts": [{"path": path, "sha256": words.sha256(content), "bytes": len(content)} for path, content in sorted(parts.items())],
    }
    out["names"] = unique_names(out)
    out["digest"] = words.sha256(json.dumps(out["parts"], separators=(",", ":")).encode())
    parts["release.json"] = words.dumps(out)
    return parts


def add_owns(package, parts):
    """the Setup lists every key the package writes in the operator's own key space (owns, core/sql/packages/apply.sql): the records the
    core's apply holds as this package's, beside what the Setup files. owns confers nothing: no sight, change, grant or filing. A
    record in a Group's key space is not listed (owns is keys under the lander only); the release record is not either, since every
    release is kept"""
    if "setup.json" not in parts:
        return
    setup = json.loads(parts["setup.json"])
    seeds = [json.loads(c) for p, c in parts.items() if p.endswith(".seed.json") and p != "setup.json.seed.json"]
    owns = sorted({s["key"] for s in seeds if not s.get("space")})
    reserved = [k for k in owns if k.split(":")[0] in ("installed", "release", "setup") or
                (k.startswith("declaration:") and not k.startswith("declaration:%s/" % package.dir))]
    if reserved:                                          # keys only the installer writes, or another package's declarations
        raise Refused("%s: a seed key apply would own is reserved: %s" % (package.dir, ", ".join(reserved[:5])))
    setup["owns"] = owns
    words.add(parts, "setup.json", setup, json.loads(parts["setup.json.seed.json"]))


EVERYONE = "00000000-0000-0000-0000-000000000001"
