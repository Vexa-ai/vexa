""", on a Person page: "Last met: Can't check" with no reason. People's Last met says why, and the fix, for every
state the Shell's read can end in; never met names what was searched; met opens that call. No fixed per-person strings. And pkg
refuses words for a state the Shell does not know."""
import json, os, sys, copy
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.dirname(os.path.abspath(__file__))]
from where import FULL  # noqa: E402
from pkg import disk
from pkg.compiler import compile_package
from pkg.load import Refused

failed = 0
def check(what, ok, why=""):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else why)

S = disk.from_disk(FULL)
parts = compile_package(S, "people")
entry = [json.loads(v) for k, v in parts.items() if k.startswith("types/Person.json")][0]
lv = entry["list_view"]["linked"]["last_met"]
says = lv.get("says", {})
check("Last met has words for every state: never, off, cut, hidden, unread, unknown",
      set(says) == {"never", "off", "cut", "hidden", "unread", "unknown"}, sorted(says))
check("each Can't check says why after the colon, never a bare Can't check",
      all(w.startswith("Can’t check: ") and len(w) > len("Can’t check: ") + 5 for k, w in says.items() if k != "never"), says)
check("not connected names the fix: where to connect calls", "connect them under Connections" in says["off"], says["off"])
check("a read cut short says too many calls to read here", says["cut"] == "Can’t check: too many calls to read here", says["cut"])
check("never met names what was searched: calls always, the calendar only while one is connected",
      says["never"] == "Never met · searched {searched}" and lv["searched"] == [{"name": "calls"}, {"name": "calendar", "provider": "calendar"}], lv)
check("met opens that call: the newest one's id fills last_met_call, no stored field",
      lv["opens"] == "last_met_call" and "last_met_call" not in json.loads(parts["kinds/Person.json"])["fields"])
page = json.dumps(entry["composition"]["page"])
check("the Person page's Last met links to that call", '"opens": {"read": "it", "of": "/fields/last_met_call"}' in page)
check("no person is named in the words", not any(c in json.dumps(says) for c in ("@",)))

import re, shutil, tempfile
src = open(os.path.join(FULL, "1_shell", "view.catalog.json")).read()
check("the catalog the Shell provides names the same six states its page draws", all('"%s"' % k in src for k in ("never", "off", "cut", "hidden", "unread", "unknown"))
      and 'var SAYS = ["never", "off", "cut", "hidden", "unread", "unknown"]' in open(os.path.join(FULL, "1_shell", "ui", "host.js")).read())

def refused(old, new):   # People with one change, built from a copy, once for each place old is written (Person's and Company's
    # Last met say the same words): refused at build every time?
    t = open(os.path.join(FULL, "2_people", "package.py")).read()
    at = [m.start() for m in re.finditer(re.escape(old), t)]
    assert at, old
    for i in at:
        tmp = tempfile.mkdtemp()
        try:
            shutil.copytree(FULL, os.path.join(tmp, "packages"))
            open(os.path.join(tmp, "packages", "2_people", "package.py"), "w").write(t[:i] + new + t[i + len(old):])
            try: compile_package(disk.from_disk(os.path.join(tmp, "packages")), "people"); return False
            except Refused: pass
        finally: shutil.rmtree(tmp)
    return True
check("pkg refuses words for a state the Shell does not know", refused('"unknown": "Can', '"later": "Can'))
check("pkg refuses a searched source with no name", refused('{"name": "calendar", "provider": "calendar"}', '{"provider": "calendar"}'))
check("pkg refuses opens that is no field name", refused('"opens": "last_met_call"', '"opens": "Last met call"'))
sys.exit(failed > 0)
