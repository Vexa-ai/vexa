"""sweep_bots_test.py · Meetings' hourly sweep reaches every Vexa user. A VexaUser is keyed account_by_vexa_user:<id> in the Vexa
users group's key space and filed in its Person's own accounts, never in the sweep's scope (meetings:scope): a for_each over the
scope finds none, so the sweep never ran. It reads that key space, which Meetings' identity is a member of (worker.for_each_nodes:
with space, run_as must be a member). Run from core/brain/: python3 pkg/tests/sweep_bots_test.py"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES
from pkg import disk
from pkg.compiler import compile_package

fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok: fails.append(name)


def text(v): return v.decode("utf-8") if isinstance(v, bytes) else v


meet = compile_package(disk.from_disk(PACKAGES), "meetings")
sweep = json.loads(text(meet.get("automations/sweep-bots.json") or "{}"))
fe = (sweep.get("trigger") or {}).get("for_each") or {}
check("every hour, over the VexaUsers in the Vexa users group's key space (where VexaUserFromConnect keys them)",
      (sweep.get("trigger") or {}).get("every") == 3600 and fe.get("kind") == "VexaUser" and fe.get("space") == "@seed:base:service-accounts-group", sweep.get("trigger"))
conn = json.loads(text(meet.get("automations/vexa-user-from-connect.json") or "{}"))
made = [s for s in conn.get("steps") or [] if s.get("action") == "create"]
check("the same key space VexaUserFromConnect writes them in",
      bool(made) and made[0].get("key", {}).get("space") == fe.get("space") and made[0]["key"].get("prefix") == "account_by_vexa_user", made[:1])
st = sweep.get("steps") or []
check("each read as its own Person, through the list mapping",
      len(st) == 1 and st[0].get("call") == "meetings.list" and st[0].get("as") == {"copy": "record.person"} and st[0].get("mapping"), st)

print("sweep bots: %d failed" % len(fails) if fails else "sweep bots: all ok")
sys.exit(1 if fails else 0)
