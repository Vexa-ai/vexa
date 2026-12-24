"""python3 installer/pkg/tests/account_new_cap_test.py · install refuses a release whose account.new keys, with the ones other packages
have landed on the brain, would pass the core's NEW_ACCOUNT_MAX: past it the core gives every new account nothing (calendars and
meetings included). The cap is read from the pinned core, never copied; today's core has none, so the checks below
run with one of 8. One line; exit 1 on any failure."""
import inspect, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from fake import FakeBrain
from pkg import install
from pkg.corepath import core_path
from pkg.load import Refused

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

src = open(core_path("api", "connections.py")).read()
pinned = re.search(r"^NEW_ACCOUNT_MAX\b.*", src, re.M)
check("1 the cap is the pinned core's own NEW_ACCOUNT_MAX, read from its source: it sets none", install.core_constant("NEW_ACCOUNT_MAX") is None and not pinned, pinned and pinned.group(0))
check("1a another of the core's numbers is still read", install.core_constant("ENTRY_BODY_CAP") == 4096)
check("1b install names no number of its own for it", not re.search(r"NEW_ACCOUNT_MAX\s*=|cap\s*=\s*\d", open(inspect.getsourcefile(install)).read()))
check("1c plan checks it before anything is written", "check_account_new(B, manifest, parts)" in inspect.getsource(install.plan))

def brain(landed, unlanded=()):
    """landed: {package: [keys]} in a Setup landed on "all"; unlanded: the same, in a Setup that is not"""
    B = FakeBrain()
    for package, keys, lands in [(p, k, True) for p, k in landed.items()] + [(p, k, False) for p, k in unlanded]:
        setup = B.add("setup:" + package, {"kind": "Setup", "name": package, "version": 1})
        if lands: B.links.add((install.EVERYONE, setup, install.LANDING))
        for key in keys:
            d = B.add("declaration:%s/%s" % (package, key), {"kind": "GlobalDeclaration", "key": key, "value": {}})
            B.links.add((d, setup, "in"))
    return B

def release(package, keys):
    parts = {"declarations/%s.json" % k: json.dumps({"kind": "GlobalDeclaration", "key": k, "value": {}}) for k in keys}
    parts.update({p + ".seed.json": "{}" for p in list(parts)})
    return {"package": package}, parts

def refused(B, package, keys):
    try: install.check_account_new(B, *release(package, keys)); return None
    except Refused as e: return str(e)

saved = install.core_constant                       # a core that sets one, at 8
install.core_constant = lambda name, path=None: saved(name) if saved(name) is not None else 8
now = {"Meetings": ["account.new:accounts", "account.new:meetings", "account.new:transcripts", "account.first_grant"], "Calendar": ["account.new:calendars", "connect:calendar"]}
check("2 under the cap: People's contacts beside the 4 landed", refused(brain(now), "People", ["account.new:contacts"]) is None)
check("3 at the cap exactly (8) it installs", refused(brain(now), "Extra", ["account.new:a%d" % i for i in range(4)]) is None)
why = refused(brain(now), "Extra", ["account.new:a%d" % i for i in range(5)])
check("4 a ninth is refused, naming the count, the cap, its own keys and who landed the others",
      why and "9 keys" in why and "cap of 8" in why and "account.new:a4" in why and "account.new:calendars (Calendar)" in why, why)
full = dict(now, Extra=["account.new:a%d" % i for i in range(4)])
check("5 a package's own landed Setup is not counted twice: reinstalling it at the cap installs", refused(brain(full), "Extra", ["account.new:a%d" % i for i in range(4)]) is None)
check("5b one key two packages declare counts once (the core reads one key)", refused(brain(full), "Other", ["account.new:meetings"]) is None)
check("6 a Setup not landed on «all» counts for nothing", refused(brain(now, [("Draft", ["account.new:d%d" % i for i in range(9)])]), "People", ["account.new:contacts"]) is None)
check("7 a release that declares no account.new is never held back by the others", refused(brain(dict(now, Big=["account.new:b%d" % i for i in range(9)])), "Plain", ["connect:x"]) is None)
check("7b but adding one to a brain already past the cap is refused", refused(brain(dict(now, Big=["account.new:b%d" % i for i in range(9)])), "People", ["account.new:contacts"]) is not None)
import pkg.corepath as CP
saved_path = install.__dict__.get("core_path")
real = CP.core_path
CP.core_path = lambda *parts: "/nonexistent/core/" + "/".join(parts)
check("8b a pinned core that cannot be read refuses the install (fail-closed), naming bin/materialise",
      (refused(brain(now), "People", ["account.new:contacts"]) or "").count("bin/materialise") == 1)
CP.core_path = real
install.core_constant = saved
check("8 a core that sets no such cap holds nothing back", refused(brain(full), "Extra2", ["account.new:z"]) is None)
print("account.new cap: %s" % ("all hold" if not failed else "%d FAILED" % failed))
sys.exit(failed > 0)
