"""Piece 27 (mock screen 3): Support's list, who waits for an answer. Grouped Late, Today, Tomorrow, Later by when it is owed (the
Shell's Entry view group "due"); worth a month as money, blank until a source says, so it reads as missing; the reply's state, which
the ticket's moves keep true: sent (waiting) reads Answered, the customer writing again reads Needs you."""
import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.corepath import packages_root  # noqa: E402
import automations as core
from pkg import disk
from pkg.compiler import compile_package

parts = compile_package(disk.from_disk(packages_root()), "support")
body = lambda path: json.loads(parts[path])
failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


t = body("types/Ticket.json"); vw = t["list_view"]
check("the list's columns are the mock's: Question, Who asks, What failed, Worth a month, Answer, Reply",
      t["list_columns"] == ["title", "asks", "failed", "worth", "due", "reply"]
      and vw["headers"] == {"title": "Question", "asks": "Who asks", "failed": "What failed", "worth": "Worth a month", "due": "Answer",
                            "reply": "Reply"}, (t["list_columns"], vw.get("headers")))
check("a Let down tab beside the stages: the tickets that say what failed, whatever their stage",
      vw.get("cuts") == {"let_down": {"label": "Let down", "exists": "failed"}}, vw.get("cuts"))
lk = (vw.get("linked") or {}).get("asks") or {}
check("Who asks is worked out from the ticket's About links out: the Companies and Persons, each its name",
      lk.get("dir") == "out" and lk.get("kind") == ["Company", "Person"] and lk.get("names") == "name" and isinstance(lk.get("link"), int), lk)
check("Who asks is no field of a Ticket and no list order: it is drawn, never stored or sorted",
      "asks" not in body("kinds/Ticket.json")["fields"] and "asks" not in t.get("list_orders", []), t.get("list_orders"))
check("grouped by when it is owed; due drawn as a due time, worth as money", vw["group"] == "due" and vw["as"] == {"due": "due", "worth": "money"})
check("a ticket with no reply state reads Needs you; ready reads Draft is ready; answered reads Answered",
      vw["blanks"] == {"reply": "needs_you"} and vw["labels"]["reply"] == {"needs_you": "Needs you", "ready": "Draft is ready", "answered": "Answered"})
f = body("kinds/Ticket.json")["fields"]
check("Ticket declares worth (a whole number of dollars, not required: none until a source says) and reply's three states",
      "worth" in f and not f["worth"].get("required") and set(f["reply"].get("values", [])) == {"needs_you", "ready", "answered"}, (f.get("worth"), f.get("reply")))
rs, cr = body("automations/reply-sent.json"), body("automations/customer-replied.json")
check("a ticket moved to waiting reads Answered", rs["trigger"] == {"on": "change", "kind": "Ticket", "field": "stage"}
      and rs["steps"] == [{"action": "set_field", "on": "record", "field": "reply", "value": "answered"}]
      and core.holds(rs["when"], {"record": {"stage": "waiting"}}) and not core.holds(rs["when"], {"record": {"stage": "solved"}}))
check("back to open from waiting (the customer wrote) reads Needs you; open from anywhere else changes nothing",
      cr["steps"] == [{"action": "set_field", "on": "record", "field": "reply", "value": "needs_you"}]
      and core.holds(cr["when"], {"record": {"stage": "open"}, "prev": {"stage": "waiting"}})
      and not core.holds(cr["when"], {"record": {"stage": "open"}, "prev": {"stage": "solved"}}))
check("draft_reply still marks the draft ready", '"ready"' in json.dumps(body("tools/draft_reply.json")))
sys.exit(failed > 0)
