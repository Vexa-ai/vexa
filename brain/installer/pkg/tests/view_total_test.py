"""view_total_test.py · a View's total(...) read (Shell 1.84, the billing page's ledger): the core's sum of one number field over
the records linked to the page's record by one package link, of one kind, as a composition.v1 read {call: sum}. The link is a
declared LinkKind or its bare code (100-999), never a core link; dir in or out; field and of are names.
Run from brain/: python3 installer/pkg/tests/view_total_test.py"""
import ast, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.words.view import total_read
from pkg.read import Refused

failed = 0
def check(name, good, why=None):
    global failed
    print(("ok   " if good else "FAIL ") + name + ("" if good else " " + repr(why)))
    if not good: failed += 1

CODES = {"Billed": 109, "PartOf": ["in", "owned_by"]}
def find(what, name):
    if what != "link_code" or name not in CODES: raise Refused("no LinkKind " + name)
    return CODES[name]
def read(src):
    return total_read(ast.parse(src, mode="eval").body, "Billing.View.credits", find)
def refused(src):
    try: read(src); return False
    except Refused: return True

G = ', group="billing:group"'
r = read('total(it, 109, dir="in", field="amount_uusd", of="Credit"' + G + ')')
check("a bare code: a sum read over the page's record, its group by key, watched", r == {"call": "sum", "watch": True,
      "args": {"node": {"subject": True}, "kind": 109, "dir": "in", "field": "amount_uusd", "of": "Credit", "group": {"key": "billing:group"}}}, r)
r = read('total(it, Billed, field="total_uusd"' + G + ')')
check("a declared LinkKind gives its code; dir in by default; of may be left out", r["args"] == {"node": {"subject": True}, "kind": 109, "dir": "in", "field": "total_uusd", "group": {"key": "billing:group"}}, r)
check("no group: refused (the core sums nothing without one)", refused('total(it, 109, field="x")'))
check("a group is a key, never an id or anything else", refused('total(it, 109, field="x", group="22222222-2222-4222-8222-222222222222")') and refused('total(it, 109, field="x", group="billing group")'))
check("a core link (PartOf maps to in and owned_by) is refused: one package link only", refused('total(it, PartOf, field="x"' + G + ')'))
check("a code under 100 is refused", refused('total(it, 5, field="x"' + G + ')'))
check("dir is in or out", refused('total(it, 109, dir="up", field="x"' + G + ')'))
check("field is a name", refused('total(it, 109, field="x; drop"' + G + ')') and refused('total(it, 109' + G + ')'))
check("of is a kind name", refused('total(it, 109, field="x", of="credit"' + G + ')'))
check("only dir, field, of, group and readers", refused('total(it, 109, field="x", where="y"' + G + ')'))
r = read('total(it, 109, field="x"' + G + ', readers="ledger:readers")')
check("readers: another group by its key, carried to the host", r["args"].get("readers") == {"key": "ledger:readers"}, r)
check("readers is a key, never an id, and never the group itself", refused('total(it, 109, field="x"' + G + ', readers="22222222-2222-4222-8222-222222222222")')
      and refused('total(it, 109, field="x"' + G + ', readers="billing:group")') and refused('total(it, 109, field="x"' + G + ', readers=3)'))
check("no readers: none in the read", "readers" not in read('total(it, 109, field="x"' + G + ')')["args"])
check("over the page's own record only", refused('total(other, 109, field="x"' + G + ')'))
print("view total: %s" % ("all passed" if not failed else "%d failed" % failed)); sys.exit(1 if failed else 0)
