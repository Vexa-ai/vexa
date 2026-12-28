"""The files a package serves: icons, styles, scripts, each with its version."""
import ast
import fnmatch
import hashlib
import json
import re

from pkg.read import Refused
from pkg.words import SEEN_BY_ALL, add, seed


def add_files(package, parts):
    """the files the package names (code the Shell runs, for one), carried as they are; a file sent but not named is refused, and so
    is one that is not UTF-8 text, since the release keeps its files as text"""
    named = set()
    for pattern in package.line.get("files") or ():
        hits = sorted(path for path in package.files if fnmatch.fnmatch(path, pattern))
        if not hits:
            raise Refused("%s: files %r match nothing" % (package.dir, pattern))
        named.update(hits)
    modules = getattr(package, "modules", set())
    named.difference_update(modules)
    if any(path.startswith("src/") and path.endswith(".py") for path in named):
        raise Refused(f"{package.dir}: src/ is reserved for declarative Python modules")
    made = sorted(p for p in named if p.startswith(("types/", "kinds/")) or p in ("setup.json", "release.json")
                  or p.endswith(".seed.json"))
    if made:                                            # the compiler's own parts: a named file never stands in for one
        raise Refused("%s: files named where the compiler writes its own parts (types/, kinds/, setup.json, release.json, "
                      "*.seed.json): %s" % (package.dir, ", ".join(made)))
    stray = sorted(set(package.files) - named - {"package.py"} - getattr(package, "modules", set()))
    if stray:
        raise Refused("%s: files sent that the package does not name: %s" % (package.dir, ", ".join(stray)))
    for path in sorted(named):
        content = package.files[path]
        if isinstance(content, bytes):
            try:
                content.decode()
            except UnicodeDecodeError:
                raise Refused("%s: files %s is not UTF-8 text: a package carries text files only" % (package.dir, path)) from None
        parts[path] = content.encode() if isinstance(content, str) else content


ICON_SVG = re.compile(r'^<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="none" stroke="currentColor" '
                      r'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">((?:<path d="[^"<>]+"/>)+)</svg>\s*$')


def icons_of(shell):
    """{name: [path data]} from the Shell package's ui/icons/*.svg; a file that is not one 20 px, stroke-only icon is refused"""
    out = {}
    for path, content in shell.files.items():
        if not (path.startswith("ui/icons/") and path.endswith(".svg")):
            continue
        name, text = path[len("ui/icons/"):-4], content.decode() if isinstance(content, bytes) else content
        m = ICON_SVG.match(text)
        if not m or "fill=" in m.group(1):
            raise Refused("%s: icon %s is not a 20 px stroke-only icon (viewBox 0 0 20 20, fill none, paths only)" % (shell.dir, path))
        out[name] = re.findall(r'<path d="([^"]+)"/>', m.group(1))
    return out


#    web.shell names ({path: node id}) from the root, and /panel (where sign-in lands) as the host page; the Shell's install writes
#    one ShellFile per served path, so what is served is exactly the installed Shell ────────────────────────────────────────

SERVED = "/panel/next"          # the address before a Shell declared its own (Shell <= 1.2.49)
HOST_PAGE = "ui/host.html"
SERVED_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json",
                ".svg": "image/svg+xml", ".html": "text/html; charset=utf-8"}


def served_at(parts):
    """the address the Shell declares in its package.py (serves=...), else SERVED"""
    at = parts.get("_shell_serves")                                 # set by add_served before package.py joins the parts
    return (at.decode() if isinstance(at, bytes) else at) if at else shell_word(parts, "serves", SERVED)


def shell_word(parts, word, otherwise):
    """what the Shell's package.py says for one word of its Package line"""
    src = parts.get("package.py")
    if src is None:
        return otherwise
    for node in ast.parse(src.decode() if isinstance(src, bytes) else src).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "package":
            for k in node.value.keywords:
                if k.arg == word:
                    return ast.literal_eval(k.value)
    return otherwise


def joined(parts, files, base):
    """files with each joined file the Shell names (joined = {"ui/<file>": [its sources, in order]}) made from its sources, each after
    a comment line with its name, and served alone: its sources are not served by themselves. A source that is not there is refused."""
    for at, sources in shell_word(parts, "joined", {}).items():
        missing = [one for one in sources if one not in parts]
        if missing:
            raise Refused("Shell: joined %s names %s, which the package does not have" % (at, ", ".join(missing)))
        text = "".join("/* %s */\n%s\n" % (one, text_of(parts[one])) for one in sources)
        for one in sources:
            files.pop(base + "/" + one[len("ui/"):], None)
        files[base + "/" + at[len("ui/"):]] = at_written(text, base)
    return files


def text_of(content):
    return content.decode() if isinstance(content, bytes) else content


def served_files(parts):
    """{served path: bytes}: ui/* (not .md) at <serves>/<rest>, every generated contracts/*.json at <serves>/<its name>, and
    the host page at <serves> and /panel"""
    at = served_at(parts)
    base = at.rstrip("/")
    files = {}
    for path, content in parts.items():
        if path.startswith("ui/") and not path.endswith(".md"):
            if path.endswith((".js", ".html")):
                content = at_written(content, base)
            files[base + "/" + path[len("ui/"):]] = content
        elif path.startswith("contracts/") and path.endswith(".json"):
            files[base + "/" + path.rsplit("/", 1)[-1]] = content
    joined(parts, files, base)
    files[at] = files["/panel"] = versioned(at_written(parts[HOST_PAGE], base), files, base)
    return files


def at_written(content, base):
    """{/*shell-at*/} in a Shell file is the address its package.py declares (serves=), without a trailing "/" ("" for the root)"""
    if isinstance(content, bytes):
        return content.replace(b"{/*shell-at*/}", base.encode())
    return content.replace("{/*shell-at*/}", base)


def versioned(page, files, base=SERVED):
    """the host page with each Shell file it links named by its bytes (?v=<16 hex of its sha256>): the core keeps a file
    asked for that way a year with no revalidation, and new bytes are a new address, so a new version shows at once"""
    text = page.decode() if isinstance(page, bytes) else page
    v = {path: hashlib.sha256(c if isinstance(c, bytes) else c.encode()).hexdigest()[:16] for path, c in files.items()}
    text = re.sub(r'((?:src|href)=")(%s/[A-Za-z0-9_.-]+)(")' % re.escape(base),
                  lambda m: m.group(1) + m.group(2) + ("?v=" + v[m.group(2)] if m.group(2) in v else "") + m.group(3), text)
    names = {path.rsplit("/", 1)[-1]: h for path, h in v.items() if path.endswith(".json")}
    text = text.replace("{/*shell-v*/}", json.dumps(names, sort_keys=True))
    return text.encode() if isinstance(page, bytes) else text


def add_served(parts, at=None):
    """the ShellFiles and shell:paths (what the core reads today); returns the {path: id} map the Shell declares as web.shell,
    which a core reading landed declarations serves /panel from; its Setup holds every ShellFile it names"""
    if at:
        parts["_shell_serves"] = at
    files = served_files(parts)
    at = served_at(parts)
    parts.pop("_shell_serves", None)
    pre = "shell:next:" if at == SERVED else "shell:file:"        # a new address is new records; the old ones stay as they are
    host = at if at != "/" else "/index"                          # a seed key never ends in "/": named_in() reads @seed:<key> to its last word
    keys = {path: pre + (host if path in ("/panel", at) else path) for path in files}
    for path in sorted(files):
        if path == "/panel" and at != "/panel":
            continue                                              # the same node as the host page at <serves>
        content = files[path]
        add(parts, "served" + path + ".json", {"kind": "ShellFile", "name": "panel shell " + path,
            "content_type": SERVED_TYPES.get("." + path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ".html",
                                             "application/octet-stream"),
            "content": content.decode() if isinstance(content, bytes) else content}, seed(keys[path], 40, see=SEEN_BY_ALL))
    paths = {path: "@seed:" + keys[path] for path in sorted(files)}
    add(parts, "served/paths.json", {"kind": "PathMap", "name": "panel shell paths", "content_type": "application/json",
                                     "content": json.dumps(paths, ensure_ascii=False)}, seed("shell:paths", 41, see=SEEN_BY_ALL))
    return paths


# the parts compile_package writes itself from a declaration (Colors, Icons, Words, components): never sent, so a release's
# files are compiled again (install/in_force.py written_files) only without them
GENERATED = frozenset({"ui/colors.css", "contracts/colors.json", "contracts/icons.json", "contracts/words.json",
                       "contracts/composition.v1/components.json"})
