"""A package names a list of values once, at its top level (NAME = ["...", ...]), and its automations' conditions read it:
`p not in NAME` is one ne per value (the core has no "not in"), `p in NAME` the core's own `in`. A for_each's when may be the
same [condition, ...] list. python3 installer/pkg/tests/named_list_test.py"""
import ast, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg.words import automation as A
from pkg.words.readers import read_package
from pkg.read import Refused

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:300]))

LISTS = {"FREE": ["gmail.com", "qq.com"]}
def name(w):
    return list(LISTS[w]) if w in LISTS else "@seed:collection:t/items" if w == "Items" else None

class Spec:
    def __init__(s, when=None, trigger='create_on(kind="Item")'):
        src = "scope = Items\ntrigger = %s\n%ssteps = [do.set_field(on=\"record\", field=\"seen\", value=\"yes\")]\ninterval = 60" % (
            trigger, "when = %s\n" % when if when else "")
        s.lines = {a.targets[0].id: a.value for a in ast.parse(src).body}; s.doc = "a test automation"; s.where = "Test.Auto"

def body(**kw): return A.automation_body(Spec(**kw), name, "@identity:automations:t")[0]
def refused(**kw):
    try: body(**kw); return False
    except Refused: return True

NE = [{"path": "record.domain", "op": "ne", "value": ""}, {"path": "record.domain", "op": "ne", "value": "gmail.com"},
      {"path": "record.domain", "op": "ne", "value": "qq.com"}]
check("1 not in a named list: one ne per value, in its order, after the conditions before it",
      body(when='[record.domain != "", record.domain not in FREE]')["when"] == {"all": NE})
typed = body(when='[record.domain != "", record.domain != "gmail.com", record.domain != "qq.com"]')["when"]
check("1a the same as the chain typed out", typed == {"all": NE})
check("2 in a named list: the core's in", body(when="[record.domain in FREE]")["when"] == {"all": [{"path": "record.domain", "op": "in", "value": ["gmail.com", "qq.com"]}]})
check("2a isin(p, NAME) too", body(when="[isin(record.domain, FREE)]")["when"] == body(when="[record.domain in FREE]")["when"])
check("2b a list written in place", body(when='[record.domain not in ["gmail.com", "qq.com"]]')["when"] == {"all": NE[1:]})
fe = body(trigger='every(3600, for_each={"kind": "Item", "when": [record.domain != "", record.domain not in FREE]})')["trigger"]["for_each"]
check("3 a for_each's when as a [condition, ...] list", fe == {"kind": "Item", "when": {"all": NE}}, fe)
fe2 = body(trigger='every(3600, for_each={"kind": "Item", "when": {"all": [{"path": "record.domain", "op": "ne", "value": ""}]}})')["trigger"]["for_each"]
check("3a a for_each's plain dict when is kept as written", fe2["when"] == {"all": [NE[0]]}, fe2)
check("4 not in a name that is no list: refused", refused(when="[record.domain not in Items]") and refused(when="[record.domain not in NOPE]"))
LISTS["MANY"] = ["d%d.com" % i for i in range(16)]
check("5 a chain past the core's 16 conditions: refused", refused(when='[record.domain != "", record.domain not in MANY]'))

def load(src):
    return read_package("t", {"package.py": ('"""t"""\nfrom pkg import Package\n' + src + '\npackage = Package("T", "1.0.0")\n').encode()})
check("6 a package's top-level NAME = [...] is read", load('FREE = ["a.com", "b.com"]').lists == {"FREE": ["a.com", "b.com"]})
def load_refused(src):
    try: load(src); return False
    except Refused: return True
check("6a only UPPER_CASE names, lists of text or numbers, each value once, never empty",
      load_refused('free = ["a.com"]') and load_refused('FREE = "a.com"') and load_refused('FREE = []')
      and load_refused('FREE = ["a.com", "a.com"]') and load_refused('FREE = [{"a": 1}]') and load_refused('FREE = [True]'))
check("6b declared twice: refused", load_refused('FREE = ["a.com"]\nFREE = ["b.com"]'))
check("6c more values than a condition list holds: refused", load_refused("FREE = %r" % ["d%d" % i for i in range(17)]))
sys.exit(failed > 0)
