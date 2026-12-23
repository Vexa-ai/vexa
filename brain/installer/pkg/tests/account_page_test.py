"""Piece 25: the One account page (mock screen 2) and a Company's bots (mock screen 18). Each number comes from a field VexaAccount
declares, or says Can't check with why on hover: never a made-up one."""
import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer")]
from pkg.corepath import packages_root  # noqa: E402
from pkg import disk
from pkg.compiler import compile_package

parts = compile_package(disk.from_disk(packages_root()), "people")
body = lambda path: json.loads(parts[path])
failed = 0


def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)


acc = body("types/VexaAccount.json")["composition"]["page"]
top = acc["kids"][0]
rows = {r["label"]: r for r in top["kids"][0]["p"]["rows"]}
declared = set(body("kinds/VexaAccount.json")["fields"])
check("the account page opens on its four numbers, in the mock's order", top["p"]["title"] == "This account" and list(rows) ==
      ["Worth a month", "Pays now", "Meetings this week", "Meetings last week", "Open questions"], list(rows))
check("meetings this week and last are the weekly bot counts VexaAccount declares, as counts",
      rows["Meetings this week"]["value"] == {"read": "it", "of": "/fields/bots_this_week"} and rows["Meetings last week"]["value"] == {"read": "it", "of": "/fields/bots_last_week"}
      and {"bots_this_week", "bots_last_week"} <= declared and rows["Meetings this week"]["as"] == "count")
nosrc = [l for l in ("Worth a month", "Pays now", "Open questions")]
check("worth, pays now and open questions have no source yet: blank, so the page says Can't check, and why on hover",
      top["kids"][0]["p"]["missing"] == "Can’t check" and all(rows[l]["value"] == "" and rows[l]["note"].startswith("no source yet") for l in nosrc))
check("every value the page reads is a field VexaAccount declares", all(f in declared for f in
      __import__("re").findall(r'"/fields/(\w+)"', json.dumps(acc))), sorted(set(__import__("re").findall(r'"/fields/(\w+)"', json.dumps(acc))) - declared))
co = json.dumps(body("types/Company.json")["composition"]["page"])
check("a company with Vexa accounts says Can't check for its bots until bot outcomes per account are read",
      '"title": "Its bots"' in co and "bot outcomes per account aren't read" in co)

# the usage rows say what each number counts, the share of bots that got in, a low-share
# line computed when drawn (no account named, nothing written), and when vexa.ai's accounts were last synced (the record's own time)
use = [k for k in json.loads(json.dumps(acc))["kids"][1]["kids"][0]["kids"][0]["kids"] if k["c"] == "kv"][0]
ur = {r["label"]: r for r in use["p"]["rows"]}
check("Sent is bots asked for", ur["Sent"]["value"] == {"read": "it", "of": "/fields/sent"} and ur["Sent"]["note"] == "bots asked for", ur.get("Sent"))
check("«Got in and transcribed» replaces «Transcribed», with what it counts on hover",
      "Transcribed" not in ur and "Meetings transcribed" not in ur and ur["Got in and transcribed"]["value"] == {"read": "it", "of": "/fields/transcribed"}
      and ur["Got in and transcribed"]["note"] == "the bot joined and we stored at least one transcript line", list(ur))
check("Hours are hours of those meetings", ur["Hours"]["note"] == "hours of those meetings", ur.get("Hours"))
sh = ur.get("Of those sent", {})
check("a share line: transcribed out of sent, «3 of 271 (1%)» in the page's words",
      sh.get("value") == {"read": "it", "of": "/fields/transcribed"} and sh.get("out_of") == {"read": "it", "of": "/fields/sent"} and sh.get("share") == "{n} of {of} ({p}%)", sh)
check("the low-share line: at least 20 sent and under 20% got in, computed when drawn",
      sh.get("low") == "Most bots don’t end with a transcript" and sh.get("low_min") == "20" and sh.get("low_pct") == "20", sh)
check("«From vexa.ai accounts, as of» the record's own last write, no new field",
      ur["From vexa.ai accounts, as of"]["value"] == {"read": "it", "of": "/written_at"} and "written_at" not in declared, ur.get("From vexa.ai accounts, as of"))
check("no account is named in the page", not any(x in json.dumps(acc) for x in ("@", "user_id\": \"")), "")
pe = json.dumps(body("types/Person.json")["composition"]["page"])
check("a person's Vexa usage says the same words, with the same share and low line",
      all(w in pe for w in ('"Sent"', '"Got in and transcribed"', '"hours of those meetings"', '"{n} of {of} ({p}%)"', '"low_min": "20"'))
      and '"Transcribed"' not in pe and '"Meetings sent"' not in pe)
sys.exit(failed > 0)
