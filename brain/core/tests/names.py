# Finds a call to a name that no longer exists, before any test runs. Exit 1 and file:line for each find.
#   python3 names.py <brain folder> <catalog>      the catalog is what names.sh reads from a base loaded by sql/order
# (1) module.name where module is an imported module  (2) a name a function reads and nobody sets
# (3) a core function, table or column a SQL text of Python, sql/ or sql/carry names, held against the base
# (4) core functions nobody calls, listed apart: they do not fail the run.
import ast, builtins, importlib, json, os, re, sys, types

ALLOWED = {  # "file:name": why it is not a find. Every line here has its reason.
}
root, catalog = sys.argv[1], sys.argv[2]
finds, sql_texts = [], []  # (file, line, name, what);  (file, line of text start, text)

def find(path, line, name, what):
    if f"{path}:{name}" not in ALLOWED: finds.append((path, line, name, what))

# The base: functions with their argument counts, tables with their columns, and every other name SQL may use.
procs, tables, others = {}, {}, set()
for row in open(catalog):
    kind, *f = row.rstrip("\n").split("|")
    if kind == "P": procs.setdefault(f[0], []).append((int(f[1]), int(f[2]), f[3] == "t", f[4] == "t"))
    elif kind == "C": tables.setdefault(f[0], set()).add(f[1])
    else: others.add(f[0])
columns = set().union(*tables.values())

# Python: load every module, then read its tree.
sys.path[:0] = [root, root + "/installer"]
def modules():
    for top in ("core/api", "installer"):
        for d, _, fs in os.walk(os.path.join(root, top)):
            if "/tests" in d or "__pycache__" in d: continue
            for f in sorted(fs):
                if f.endswith(".py"):
                    p = os.path.join(d, f); base = root + "/installer" if top == "installer" else root
                    yield p, os.path.relpath(p, base)[:-3].replace("/", ".").removesuffix(".__init__")

def bound(fn):  # every name a function, lambda or class body sets in itself
    names = {a.arg for a in ast.walk(fn.args) if isinstance(a, ast.arg)} if not isinstance(fn, ast.ClassDef) else set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)): names.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n is not fn: names.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)): names |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, (ast.Global, ast.Nonlocal)): names |= set(n.names)
        elif isinstance(n, ast.ExceptHandler) and n.name: names.add(n.name)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name: names.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest: names.add(n.rest)
        elif isinstance(n, ast.arg): names.add(n.arg)
    return names

def read_python(path, name):
    rel = os.path.relpath(path, root)
    try: mod = importlib.import_module(name)
    except BaseException as e: return find(rel, 1, name, f"does not load: {type(e).__name__} {e}"[:200])
    tree = ast.parse(open(path).read()); known = set(vars(mod)) | set(dir(builtins)) | {"__file__", "__name__"}
    def walk(node, scopes):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)): scopes = scopes + [bound(node)]
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and scopes and node.id not in known \
                and not any(node.id in s for s in scopes):
            find(rel, node.lineno, node.id, "read in a function, set nowhere")
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and not any(node.value.id in s for s in scopes):
            m = vars(mod).get(node.value.id)
            if isinstance(m, types.ModuleType) and not hasattr(m, node.attr):
                try: importlib.import_module(f"{m.__name__}.{node.attr}")
                except ImportError: find(rel, node.lineno, f"{node.value.id}.{node.attr}", f"module {m.__name__} has no {node.attr}")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) or isinstance(node, ast.JoinedStr):
            text = node.value if isinstance(node, ast.Constant) else "".join(v.value if isinstance(v, ast.Constant) else "0" for v in node.values)
            if re.match(r"(?is)\s*(select|insert|update|delete|with|call)\b", text): sql_texts.append((rel, node.lineno, text))
            if isinstance(node, ast.JoinedStr): return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef): walk(child, scopes)  # a class body does not hide names from what it holds
            else: walk(child, scopes)
    walk(tree, [])
for p, name in modules(): read_python(p, name)

# SQL: comments and quoted texts become spaces, so offsets keep their lines.
def plain(text, shell):
    blank = lambda m: re.sub(r"[^\n]", " ", m.group()) if m.group()[0] in "-#" else m.group()[0] + re.sub(r"[^\n]", " ", m.group()[1:-1]) + m.group()[0]
    if shell:  # of a shell script only the SQL it hands psql by -c "..."
        keep = [m.span(1) for m in re.finditer(r'-c "([^"]*)"', text)]
        text = "".join(c if c == "\n" or any(x <= i < y for x, y in keep) else " " for i, c in enumerate(text))
    text = re.sub(r"(?s)(?<=[(,])(\s*)\$(\w+)\$.*?\$\2\$", lambda m: m.group(1) + "'" + re.sub(r"[^\n]", " ", m.group()[len(m.group(1)) + 2:]), text)
    return re.sub(r"(?m)--[^\n]*|^\s*#[^\n]*|'(?:[^']|'')*'" + ("" if shell else r'|"[^"]*"'), blank, text)
for d, _, fs in os.walk(os.path.join(root, "core/sql")):
    if "/steps" in d: continue  # steps move older bases: they name what went on purpose
    for f in sorted(fs):
        if f.endswith(".sql") or f == "carry": sql_texts.append((os.path.relpath(os.path.join(d, f), root), 1, open(os.path.join(d, f)).read()))

WORD = r"(?:public\.)?([a-z_][a-z0-9_]*)"
NOT_CALLS = {"into", "table", "references", "on", "key", "unique", "check", "as", "using", "exists", "in", "values", "function", "procedure",
             "trigger", "index", "type", "returns", "include", "with", "constraint", "domain", "policy", "view", "sequence", "exclude"}
said = {}  # function name -> how often SQL text outside its own definition calls it
def args(text, i):  # the number of arguments in the parentheses that open at i
    depth, n, empty = 0, 1, True
    for c in text[i:]:
        depth += c in "([" ; depth -= c in ")]"
        if depth == 0: return 0 if empty else n
        if depth == 1 and c == ",": n += 1
        elif depth >= 1 and c not in "( \n\t": empty = False
    return n
for rel, first, raw in sql_texts:
    text = plain(raw, rel.endswith("carry")).lower(); line = lambda at: first + text.count("\n", 0, at)
    ctes = set(re.findall(r"([a-z_][a-z0-9_]*)\s*(?:\([^()]*\))?\s+as\s+(?:not\s+)?(?:materialized\s+)?\(", text)) \
        | set(re.findall(r"table\s+as\s+([a-z_]\w*)", text)) | set(re.findall(r"create\s+(?:temp\w*\s+)?table\s+(?:if\s+not\s+exists\s+)?" + WORD, text))
    for m in re.finditer(r"([a-z_][a-z0-9_.]*)\s*\(", text):
        name, before = m.group(1), text[:m.start()].split()[-2:]
        if name.startswith("public."): name = name[7:]
        if "." in name or name in ctes: continue
        if before and before[-1] in NOT_CALLS and before[-2:] != ["execute", "function"]: continue
        if name in procs and before[-2:] == ["execute", "function"]: said[name] = 1  # a trigger's arguments are not the function's
        elif name in procs:
            said[name] = said.get(name, 0) + 1; n = args(text, m.end() - 1)
            if not any(lo - d <= n <= lo or v and n >= lo - 1 for lo, d, v, _ in procs[name]):
                find(rel, line(m.start()), name, f"called with {n} arguments; the base has " + ", ".join(f"{lo - d}..{lo}" for lo, d, _, _ in procs[name]))
        elif "_" in name and name not in others and name not in tables and name not in columns:  # a core name has a _
            find(rel, line(m.start()), name, "no such function in the base")
    for m in re.finditer(r"(?<!distinct )(?<!epoch )\b(?:from|join|insert\s+into|update)\s+" + WORD + r"\b(?!\s*[.(])", text):
        t = m.group(1)
        if t not in tables and t not in ctes and t not in others and t not in columns and t not in procs:
            find(rel, line(m.start()), t, "no such table in the base")
    for m in re.finditer(r"\binsert\s+into\s+" + WORD + r"\s*(?:as\s+\w+\s*)?\(([^()]*)\)", text):
        for c in re.findall(r"[a-z_][a-z0-9_]*", m.group(2)):
            if m.group(1) in tables and c not in tables[m.group(1)]: find(rel, line(m.start()), f"{m.group(1)}.{c}", "no such column")
    for m in re.finditer(r"\bupdate\s+" + WORD + r"(?:\s+(?:as\s+)?[a-z_]\w*)?\s+set\s+(.*?)(?:\bwhere\b|\bfrom\b|\breturning\b|;|$)", text, re.S):
        for c in re.findall(r"(?:^|,)\s*([a-z_][a-z0-9_]*)\s*=", re.sub(r"\([^()]*\)", "", m.group(2))):
            if m.group(1) in tables and c not in tables[m.group(1)]: find(rel, line(m.start()), f"{m.group(1)}.{c}", "no such column")

# (4) Core functions nobody calls: no SQL text or Python names it, sql/api_may.json does not list it, and no trigger runs it.
may = open(os.path.join(root, "core/sql/api_may.json")).read()
words = re.sub(r"(?i)function\s+(?:public\.)?\w+", "", " ".join(t for _, _, t in sql_texts)) + may + "".join(open(p).read() for p, _ in modules())
# core_made_check and core_made_rebuild call these by a name they build
made = lambda n: re.fullmatch(r"core_\w+_(check|rebuild)", n) and "core_<table>_" in open(os.path.join(root, "core/sql/operating/made.sql")).read()
unused = [n for n, o in procs.items() if not said.get(n) and not made(n) and not any(x[3] for x in o) and not re.search(r"\b%s\b" % n, words)]
for f in sorted(finds): print(f"{f[0]}:{f[1]}: {f[2]}: {f[3]}")
print("NOBODY CALLS:", " ".join(sorted(unused)))
print(f"finds {len(finds)}, python modules {sum(1 for _ in modules())}, sql texts {len(sql_texts)}, core functions {len(procs)}, nobody calls {len(unused)}")
sys.exit(1 if finds else 0)
