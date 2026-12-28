"""Rights come from rows only (decision 3): a person sees and changes what they made; another person sees nothing of it until a
grant row says so, then exactly what it says; when the row goes, the right goes with it. A missing row closes, never opens."""
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib

C = lib.Promises()
with lib.Api("door_rights") as api:
    ana, bo = api.person("Ana"), api.person("Bo")
    card = api.call("POST", "/v1/node", {"body": {"kind": "Card", "title": "plan"}}, tok=ana.tok)[1]["id"]
    see = lambda who: api.call("GET", "/v1/node/" + card, tok=who.tok)[0]
    change = lambda who, t: api.call("PUT", "/v1/node/" + card, {"body": {"kind": "Card", "title": t}}, tok=who.tok)[0]
    C.add("the maker sees their record", see(ana) == 200)
    C.add("another person without a row: not seen, and not told it exists", see(bo) in (403, 404), see(bo))
    C.add("another person without a row: cannot change it", change(bo, "taken") >= 400)
    C.add("nor add a fact to it", api.call("POST", "/v1/fact", {"node": card, "body": {"x": 1}}, tok=bo.tok)[0] >= 400)
    C.add("nor give themself a right on it", api.call("POST", "/v1/link", {"src": bo.id, "dst": card, "kind": "see"}, tok=bo.tok)[0] >= 400)
    st, ans = api.call("POST", "/v1/link", {"src": bo.id, "dst": card, "kind": "see"}, tok=ana.tok)
    C.add("the maker grants «see»", st < 300, (st, ans))
    C.add("with the row: seen", see(bo) == 200)
    C.add("«see» is not «change»", change(bo, "taken") >= 400)
    st, ans = api.call("DELETE", "/v1/link", {"src": bo.id, "dst": card, "kind": "see"}, tok=ana.tok)
    C.add("the maker takes the row back", st < 300, (st, ans))
    C.add("without the row: not seen again", see(bo) in (403, 404), see(bo))
    C.add("and the record is as its maker left it", "plan" in str(api.call("GET", "/v1/node/" + card, tok=ana.tok)[1]))
C.done("a missing right closes")
