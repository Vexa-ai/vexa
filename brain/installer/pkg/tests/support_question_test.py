"""Piece 27 (mock screen 4): one question's page. The reply first, drafted by Vexa and sent by a person, never by a tool; what
they wrote says Can't check until a support source is read; worth says Can't check. Every value read is a field Ticket declares."""
import json, os, re, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer")]
from pkg.corepath import packages_root  # noqa: E402
from pkg import disk
from pkg.compiler import compile_package

parts = compile_package(disk.from_disk(packages_root()), "support")
body = lambda path: json.loads(parts[path])
failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


page = body("types/Ticket.json")["composition"]["page"]
kids = page["kids"]
titles = [k["p"].get("title") for k in kids if k["c"] == "section"]
check("the page opens on worth and answer-by, then Reply, They wrote, Rules used here, in the mock's order",
      kids[0]["c"] == "kv" and [r["label"] for r in kids[0]["p"]["rows"]] == ["Worth a month", "Answer by"] and titles[:3] == ["Reply", "They wrote", "Rules used here"], titles)
check("worth has no source: blank, so it says Can't check, why on hover", kids[0]["p"]["missing"] == "Can’t check"
      and kids[0]["p"]["rows"][0]["value"] == "" and kids[0]["p"]["rows"][0]["note"].startswith("no source yet"))
sec = {k["p"]["title"]: k for k in kids if k["c"] == "section"}
check("They wrote says Can't check while no support source is read", sec["They wrote"]["kids"][0]["p"]["empty"].startswith("Can’t check"))
check("the Reply is the newest draft; with none it says a person sends it", sec["Reply"]["kids"][0]["p"]["look"] == "prose"
      and "you send it yourself" in sec["Reply"]["kids"][0]["p"]["empty"])
declared = set(body("kinds/Ticket.json")["fields"])
used = set(re.findall(r'"/fields/(\w+)"', json.dumps(page)))
check("every field the page reads is one Ticket declares", used <= declared, sorted(used - declared))
tool = body("tools/draft_reply.json")
blob = json.dumps(tool)
check("draft_reply writes the draft and its fact, and nothing that sends", "draft" in blob and "rules" in blob
      and not re.search(r'"(request|send|connection|call)"', blob), blob[:300])
check("draft_reply says it never sends", "never send" in tool.get("description", tool.get("about", blob)))
sys.exit(failed > 0)
