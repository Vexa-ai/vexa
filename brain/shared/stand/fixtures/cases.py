"""List the statements a test tries, as data, straight from the test's source. Used by the `hostile` and `writes` fixtures.
usage: cases.py <test.py> --fns hostile:h,rightful:r [--set SPLIT=1] [--roles O=outsider,V=owner]
Prints one JSON line per case, in the order the test runs them: id, kind, name, caller, role, statement, expect, params.
It reads the source and does not run it. A branch on a --set name is followed on the given side only; a loop over a written-out list
is unrolled; any other loop is listed once with "loop": true. Text is the source's own (no reformatting), so two machines give the same bytes."""
import ast, json, sys
src_path = sys.argv[1]; opts = dict(zip(sys.argv[2::2], sys.argv[3::2]))
fns = dict(x.split(":") for x in opts["--fns"].split(","))                       # function name -> id prefix
sets = dict((k, v == "1") for k, v in (x.split("=") for x in opts.get("--set", "").split(",") if x))
roles = dict(x.split("=") for x in opts.get("--roles", "").split(",") if x)
src = open(src_path).read(); tree = ast.parse(src)
SIG = ["name", "caller", "statement", "expect", "params"]
count = {}; out = []
def text(node, env):
    if isinstance(node, ast.Name) and node.id in env: return env[node.id]
    if isinstance(node, ast.Constant) and isinstance(node.value, str): return node.value
    return ast.get_source_segment(src, node)
def fname(call):
    f = call.func
    if isinstance(f, ast.Name): return f.id
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name): return f.value.id + "." + f.attr
def calls(stmt):
    found = []
    def walk(n):
        if isinstance(n, (ast.FunctionDef, ast.Lambda)): return
        if isinstance(n, ast.Call) and fname(n) in fns: found.append(n)
        for c in ast.iter_child_nodes(n): walk(c)
    walk(stmt); return sorted(found, key=lambda c: (c.lineno, c.col_offset))
def emit(call, env, loop):
    fn = fname(call); pre = fns[fn]; count[pre] = count.get(pre, 0) + 1
    rec = {"id": "%s%02d" % (pre, count[pre]), "kind": fn}
    for k, a in zip(SIG, call.args): rec[k] = text(a, env)
    for kw in call.keywords:
        if kw.arg: rec[kw.arg] = text(kw.value, env)
    if fn in ("C.add",): rec = {"id": rec["id"], "kind": "check", "name": rec.get("name"), "expect": "holds"}
    if fn in ("C.refused",): rec = {"id": rec["id"], "kind": fn, "name": rec.get("name"), "expect": text(call.args[2], env) if len(call.args) > 2 else None}
    if fn == "yes": rec.update(kind="accepted", rows=rec.pop("expect", "1"), expect="accepted")
    if fn in ("no", "ref"): rec.update(kind="refused", expect="refused: " + rec.get("expect", "may not"))
    if fn == "C.refused": rec.update(kind="refused", expect="refused: " + (rec["expect"] or ""))
    if "caller" in rec and roles: rec["role"] = roles.get(rec["caller"], rec["caller"])
    if loop: rec["loop"] = True
    out.append(rec)
def run(body, env, loop):
    for s in body:
        if isinstance(s, (ast.FunctionDef, ast.ClassDef)): continue
        if isinstance(s, ast.If):
            t = s.test; neg = isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not); n = t.operand if neg else t
            if isinstance(n, ast.Name) and n.id in sets:
                run(s.body if sets[n.id] != neg else s.orelse, env, loop); continue
            for c in calls(s.test): emit(c, env, loop)
            run(s.body, env, loop); run(s.orelse, env, loop); continue
        if isinstance(s, ast.For):
            it = s.iter
            if isinstance(it, ast.List) and all(isinstance(e, ast.Tuple) for e in it.elts) and isinstance(s.target, ast.Tuple):
                for e in it.elts:
                    run(s.body, dict(env, **{t.id: text(v, env) for t, v in zip(s.target.elts, e.elts)}), loop)
            else: run(s.body, env, True)
            continue
        if isinstance(s, (ast.While,)): run(s.body, env, True); continue
        if isinstance(s, (ast.With, ast.Try)):
            run(s.body, env, loop)
            for h in getattr(s, "handlers", []): run(h.body, env, loop)
            continue
        for c in calls(s): emit(c, env, loop)
run(tree.body, {}, False)
for r in out: print(json.dumps(r, ensure_ascii=False, sort_keys=False))
