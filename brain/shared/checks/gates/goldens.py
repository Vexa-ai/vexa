#!/usr/bin/env python3
"""shared/deploy/seal/goldens.py API_MD MCP_MD OUT_DIR · turns the generated docs/api-examples.md and docs/mcp-examples.md (real requests and
answers from a stand, written by core/api/docs_examples.py and mcp_examples.py) into one golden file per example. Each HTTP golden names
the contract door it is a request of ("METHOD /v1/..." as the V1 table spells it), so shared/deploy/bin/seal can check its answer's fields."""
import json, os, re, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin"))


def blocks(md):
    for sec in re.split(r"\n### ", md)[1:]:
        title, rest = sec.split("\n", 1)
        code = re.findall(r"```(?:json)?\n(.*?)\n```", rest, re.S)
        st = re.search(r"\*\*(?:HTTP )?(\d{3})\*\*", rest)
        yield title.strip(), code, int(st.group(1)) if st else None


def door_of(V1, method, path):
    parts = [x for x in path.split("?")[0].split("/") if x][1:]
    call = parts[0] if parts else ""
    for d in V1:
        if d.call == call and method in d.methods and (d.arity is None or len(parts) in d.arity):
            want = len(parts)
            for x in d.doors:
                m, p = x.split(" ", 1)
                if m == method and len([y for y in p.split("/") if y]) - 1 == want: return x
            return next((x for x in d.doors if x.startswith(method + " ")), d.doors[0])
    return None


def J(t):
    """the example's JSON; the generated docs shorten very long strings, so such an answer is kept as its text"""
    try: return json.loads(t)
    except ValueError: return {"_shortened_text": t}


def slug(t): return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:60]


def main(api_md, mcp_md, out):
    import importlib.machinery, importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "seal")
    seal = importlib.util.module_from_spec(importlib.util.spec_from_loader("seal", importlib.machinery.SourceFileLoader("seal", path)))
    seal.__loader__.exec_module(seal)
    S, _ = seal.tables()
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        if f.endswith(".json"): os.remove(os.path.join(out, f))
    n = 0
    for i, (title, code, st) in enumerate(blocks(open(api_md).read()), 1):
        req = code[0].split("\n", 1); method, path = req[0].split(" ", 1)
        body = json.loads(req[1]) if len(req) > 1 and req[1].strip() else None
        resp = J(code[1]) if len(code) > 1 else None
        g = {"face": "http", "title": title, "door": door_of(S.V1, method, path), "request": {"method": method, "path": path, "body": body},
             "status": st, "response": resp}
        json.dump(g, open(os.path.join(out, "%02d-%s.json" % (i, slug(title))), "w"), indent=1, ensure_ascii=False); n += 1
    for i, (title, code, st) in enumerate(blocks(open(mcp_md).read()), 1):
        req = J(code[0]); resp = J(code[1]) if len(code) > 1 else None
        tool = (req.get("params") or {}).get("name") if req.get("method") == "tools/call" else None
        g = {"face": "mcp", "title": title, "method": req.get("method"), "tool": tool, "request": req, "status": st, "response": resp}
        if tool is None: g["face"] = "mcp-protocol"
        json.dump(g, open(os.path.join(out, "mcp-%02d-%s.json" % (i, slug(title))), "w"), indent=1, ensure_ascii=False); n += 1
    print("goldens: %d -> %s" % (n, out))


if __name__ == "__main__":
    main(*sys.argv[1:4])
