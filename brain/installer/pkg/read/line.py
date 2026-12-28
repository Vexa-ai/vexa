"""The lines of package.py that are no class: the Package line, the imports, the record keys, the named lists."""
import ast
import copy
import re

from pkg import sdk
from .limits import cap_conditions
from .values import Refused, assigned_name, literal

BASE = "base"
AUDIENCES_PACKAGE = "audiences"   # the one declaration of audiences: Package(..., audiences={name: {gets, signup, run_by}})
RUN_BY = ("operator",)            # who adds members to an audience: today the operator's group
WORDS = {name for name in vars(sdk) if not name.startswith("_")}   # every word `from pkg import` may name: sdk.py's own list


def read_import(statement, package, where):
    for alias in statement.names:
        if alias.name == "*":
            raise Refused(where + ": import each name you use; never `import *`")
        local = alias.asname or alias.name
        if statement.module == "pkg":
            if alias.name not in WORDS:
                raise Refused("%s: pkg has no %s" % (where, alias.name))
            package.markers.add(local)
        else:
            package.imports[local] = (statement.module.split(".")[-1], alias.name)


def package_line(name, files):
    """The Package(...) line alone, as {argument: value}: enough to know which files a package names and what it uses. Everything
    else in package.py is judged when the whole package is read (package.py load)."""
    source = files.get("package.py")
    if source is None:
        raise Refused("%s: no package.py" % name)
    try:
        tree = ast.parse(source, name + "/package.py")
    except SyntaxError as e:
        raise Refused("%s/package.py: %s (line %s)" % (name, e.msg, e.lineno))
    for statement in tree.body:
        if is_package_line(statement):
            return read_package_line(statement.value, "%s line %d" % (name, statement.lineno))
    raise Refused(name + ": no `package = Package(...)`")


def is_package_line(statement):
    return isinstance(statement, ast.Assign) and assigned_name(statement) == "package"


LIST_NAME = re.compile(r"[A-Z][A-Z0-9_]*")


def is_list_line(statement):
    return bool(assigned_name(statement)) and LIST_NAME.fullmatch(assigned_name(statement)) is not None


KEY_MORE = ("via", "by")      # what a key dict may say after its prefix, in this order


def is_key_line(statement):
    return (is_list_line(statement) and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Name) and statement.value.func.id == "Key")


def key_text(node, where, what):
    value = literal(node, where)
    if not (isinstance(value, str) and value):
        raise Refused("%s: a Key's %s is text" % (where, what))
    return value


def key_more(node, where, what):
    """a Key's via (text) or by (text, or own_identity(): the identity the package's automations run as) -> its syntax node"""
    if what == "by" and isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "own_identity" \
            and not node.args and not node.keywords:
        return node
    return ast.Constant(key_text(node, where, what))


def read_keys(tree, dir_):
    """every top-level NAME = Key("<group key>", "<prefix>", via=?, by=?): NAME -> {"space", "prefix", "via"?, "by"?}; via and by
    as syntax nodes (by may be own_identity())"""
    keys = {}
    for statement in tree.body:
        if not is_key_line(statement):
            continue
        where, call, name = "%s line %d" % (dir_, statement.lineno), statement.value, assigned_name(statement)
        if len(call.args) != 2 or any(k.arg not in KEY_MORE for k in call.keywords):
            raise Refused(where + ': NAME = Key("<group key>", "<prefix>", via="<...>", by="<...>"), via and by optional')
        if name in keys:
            raise Refused("%s: %s declared twice" % (where, name))
        keys[name] = {"space": key_text(call.args[0], where, "group key"), "prefix": key_text(call.args[1], where, "prefix"),
                      **{k.arg: key_more(k.value, where, k.arg) for k in call.keywords}}
    return keys


def expand_keys(tree, keys, dir_):
    """each NAME(<value>, via=?, by=?) of a declared Key becomes, in place, the dict written out by hand:
    {"key": <value>, "space": seed("<group key>"), "prefix": "<prefix>", "via": ..., "by": ...}"""
    if not keys:
        return

    class Expand(ast.NodeTransformer):
        def visit_Call(self, node):
            if not (isinstance(node.func, ast.Name) and node.func.id in keys):
                return self.generic_visit(node)
            where, spec = "%s line %d" % (dir_, node.lineno), keys[node.func.id]
            if len(node.args) != 1 or any(k.arg not in KEY_MORE for k in node.keywords):
                raise Refused("%s: a Key is called with the key's value: %s(<value>, via=?, by=?)" % (where, node.func.id))
            more = {k.arg: key_more(k.value, where, k.arg) for k in node.keywords}
            if set(more) & set(spec):
                raise Refused("%s: %s already says %s" % (where, node.func.id, ", ".join(sorted(set(more) & set(spec)))))
            more.update({k: spec[k] for k in KEY_MORE if k in spec})
            value = self.visit(node.args[0])
            space = ast.Call(func=ast.Name(id="seed", ctx=ast.Load()), args=[ast.Constant(spec["space"])], keywords=[])
            parts = [("key", value), ("space", space), ("prefix", ast.Constant(spec["prefix"]))]
            parts += [(k, copy.deepcopy(more[k])) for k in KEY_MORE if k in more]
            out = ast.Dict(keys=[ast.Constant(k) for k, _ in parts], values=[v for _, v in parts])
            for n in ast.walk(out):
                if n is not value and not hasattr(n, "lineno"):
                    ast.copy_location(n, node)
            return out

        def visit_Name(self, node):
            if node.id in keys and isinstance(node.ctx, ast.Load):
                raise Refused("%s line %d: a Key is called with the key's value: %s(<value>)" % (dir_, node.lineno, node.id))
            return node

    body = [st for st in tree.body if not is_key_line(st)]
    for st in body:
        Expand().visit(st)
    ast.fix_missing_locations(tree)


def read_list(node, where):
    """NAME = [literal, ...]: one to the core's MAX_CONDITIONS text or number values, each once (a condition list holds no more)"""
    values = literal(node, where) if isinstance(node, ast.List) else None
    if not (isinstance(values, list) and values and all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in values)):
        raise Refused(where + ': a named list is NAME = ["<value>", ...]: text or numbers, at least one')
    if len(set(values)) != len(values):
        raise Refused(where + ": a named list holds each value once")
    cap_conditions(where, "the list", len(values))
    return values


def read_package_line(call, where):
    if not (isinstance(call, ast.Call) and getattr(call.func, "id", None) == "Package" and len(call.args) == 2):
        raise Refused(where + ': package = Package("<Name>", "<version>", ...)')
    line = {"name": literal(call.args[0], where), "version": literal(call.args[1], where)}
    for keyword in call.keywords:
        if keyword.arg not in ("uses", "files", "audience", "audiences", "rules", "serves", "joined", "identity", "provides", "catalog"):
            raise Refused("%s: Package takes uses, files, audience, audiences, rules, serves, joined, identity, provides and catalog" % where)
        line[keyword.arg] = literal(keyword.value, where)
    # read here first so a package or the Shell may declare them before
    # anything checks them (add, keep, remove): provides names a contract this package is the one source of, by role, never by
    # its name (view.catalog: the Shell's view catalog); catalog = N is the least catalog version the package's pages need
    if "provides" in line and not (isinstance(line["provides"], list) and line["provides"]
                                   and all(p in PROVIDES for p in line["provides"]) and len(set(line["provides"])) == len(line["provides"])):
        raise Refused('%s: provides = [%s], each once' % (where, ", ".join('"%s"' % p for p in PROVIDES)))
    if "catalog" in line and not (isinstance(line["catalog"], int) and not isinstance(line["catalog"], bool) and 1 <= line["catalog"] <= 10000):
        raise Refused("%s: catalog = N, the least view catalog version this package needs (a whole number from 1)" % where)
    if "serves" in line:
        if line["name"] != "Shell":
            raise Refused("%s: serves (the address the panel is served at) is the Shell's alone" % where)
        if not (isinstance(line["serves"], str) and re.fullmatch(r"/([a-z0-9-]+(/[a-z0-9-]+)*)?", line["serves"])):
            raise Refused('%s: serves is a path: "/" or "/<word>[/<word>...]"' % where)
    if "joined" in line and not (line["name"] == "Shell" and isinstance(line["joined"], dict) and all(
            isinstance(at, str) and at.startswith("ui/") and isinstance(sources, list) and sources
            and all(isinstance(one, str) and one.startswith("ui/") for one in sources) for at, sources in line["joined"].items())):
        raise Refused('%s: joined = {"ui/<file>": ["ui/<source>", ...]}, the Shell\'s alone: each file served joined from its sources' % where)
    if "identity" in line and not (isinstance(line["identity"], str)
                                   and re.fullmatch(r"automation-identity:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", line["identity"])):
        # identity: the running brain's automation identity this package's automations run as, adopted in place (its key
        # automation-identity:<the id of the automation it was made for>), so the Grants people gave it stay valid
        raise Refused('%s: identity is the key of a running automation identity: "automation-identity:<uuid>"' % where)
    if line.get("audience", "everyone") not in AUDIENCES:
        raise Refused("%s: audience is one of %s" % (where, ", ".join(AUDIENCES)))
    if "audiences" in line:
        if line["name"].lower() != AUDIENCES_PACKAGE:
            raise Refused("%s: audiences are declared in the Audiences package only" % where)
        check_audiences(line["audiences"], where)
    if "rules" in line:
        check_rules(line["rules"], where)
    return line


PROVIDES = ("view.catalog",)   # the contracts a package may provide by role
RULES_MAX = 200    # the core's MCP instructions show a Setup's rules as one line of at most 200 characters (core/api/mcp/endpoint.py _q)


def check_rules(rules, where):
    """rules = ["<what every agent that works with this package's records must do>", ...]: carried on the Setup as
    declares.rules, which every agent reads as constraints in its instructions; cut past RULES_MAX, so refused there"""
    if not (isinstance(rules, list) and rules and all(isinstance(r, str) and r.strip() for r in rules)):
        raise Refused('%s: rules = ["<one plain sentence>", ...]' % where)
    if len("; ".join(rules)) > RULES_MAX:
        raise Refused("%s: rules come to %d characters; agents see at most %d" % (where, len("; ".join(rules)), RULES_MAX))


def check_audiences(audiences, where):
    """{name: {"gets": [package, ...], "signup": "/<path>", "run_by": "operator"}}: gets is required; signup is the path a
    sign-in starts at to land in it; run_by is who adds members (today the operator's group, the default)"""
    if not isinstance(audiences, dict):
        raise Refused('%s: audiences = {"<name>": {"gets": [...], "signup": "/<path>", "run_by": "operator"}}' % where)
    paths = set()
    for name, spec in audiences.items():
        at = "%s: audience %r" % (where, name)
        if not (isinstance(name, str) and name.strip() and isinstance(spec, dict)):
            raise Refused(at + ": a name, then a mapping")
        if set(spec) - {"gets", "signup", "run_by"}:
            raise Refused(at + ": holds gets, signup and run_by only")
        if not (isinstance(spec.get("gets"), list) and spec["gets"] and all(isinstance(g, str) and g for g in spec["gets"])):
            raise Refused(at + ": gets lists the packages it gets")
        if "signup" in spec:
            path = spec["signup"]
            if not (isinstance(path, str) and re.fullmatch(r"/[a-z0-9][a-z0-9\-/]*", path)) or path in paths:
                raise Refused(at + ": signup is a path of its own, /lowercase-words")
            paths.add(path)
        if spec.get("run_by", "operator") not in RUN_BY:
            raise Refused(at + ": run_by is one of " + ", ".join(RUN_BY))


AUDIENCES = ("everyone",)      # who a package is for, as its package.py declares it


def words_used(tree):
    """(the words of the package language that a file uses, the classes it declares)"""
    return ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in WORDS},
            {n.name for n in tree.body if isinstance(n, ast.ClassDef)})


def check_imports(written, package):
    used, own = written                                 # a Type may be named as a word is (Connection): its own class
    clash = own & set(package.lists)
    if clash:
        raise Refused("%s: %s names both a class and a list" % (package.dir, ", ".join(sorted(clash))))
    missing = used - package.markers - own
    if missing:
        raise Refused("%s: uses %s without importing it from pkg" % (package.dir, ", ".join(sorted(missing))))
