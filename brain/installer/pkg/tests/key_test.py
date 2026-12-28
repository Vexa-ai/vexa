"""A record key is written once at the top of package.py, NAME = Key("<group key>", "<prefix>"), and called with the key's
value where a step names the record: NAME(copy(...)) is read as {"key": copy(...), "space": seed("<group key>"),
"prefix": "<prefix>"}, with "via" and "by" after them when given. load.py expands it before anything else reads the file, so
what compiles is the dict written out by hand. python3 installer/pkg/tests/key_test.py"""
import ast, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg.words import automation as A
from pkg.words.readers import read_package
from pkg.read import Refused

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:300]))

HEAD = '"""t"""\nfrom pkg import Package, Automation, do, fact, record, copy, seed, fact_on, own_identity%s\n'
AUTO = '''
class Charge(Automation):
    """a test automation"""
    scope = seed("operator:concern/t")
    trigger = fact_on(kind="Connection", fact_kind="hook")
    steps = [%s]
    interval = 60
'''
TAIL = '\npackage = Package("T", "1.0.0")\n'

def load(steps, keys="", imports=", Key"):
    return read_package("t", {"package.py": (HEAD % imports + keys + AUTO % steps + TAIL).encode()})

def steps_of(package):
    return ast.dump(package.automations["Charge"].lines["steps"], include_attributes=False)

def body_of(package):
    return A.automation_body(package.automations["Charge"], lambda w: None, "@identity:automations:t")[0]["steps"]

def same(keys, short, written, tree_only=False):
    a, b = load(short, keys), load(written, imports="")
    return steps_of(a) == steps_of(b) and (tree_only or body_of(a) == body_of(b))

KEYS = 'CHARGE = Key("t:group", "charge")\nACCOUNT = Key("t:group", "account")\nBYSTRIPE = Key("t:group", "account_by_stripe", via="account")\n'
check("1 NAME(copy(...)) is the key dict written out: same syntax tree, same compiled step",
      same(KEYS, 'do.set_field(on=CHARGE(copy(fact.body.id)), field="state", value="closed")',
           'do.set_field(on={"key": copy(fact.body.id), "space": seed("t:group"), "prefix": "charge"}, field="state", value="closed")'))
check("2 a literal value, and two keys in one step",
      same(KEYS, 'do.link(src=CHARGE("x"), dst=ACCOUNT(copy(fact.body.user)), kind=109)',
           'do.link(src={"key": "x", "space": seed("t:group"), "prefix": "charge"}, '
           'dst={"key": copy(fact.body.user), "space": seed("t:group"), "prefix": "account"}, kind=109)'))
check("3 via and by on the call, after prefix, in that order",
      same(KEYS, 'do.link(src="record", dst=ACCOUNT(copy(record.user), by="@seed:x", via="person"), kind=109)',
           'do.link(src="record", dst={"key": copy(record.user), "space": seed("t:group"), "prefix": "account", "via": "person", "by": "@seed:x"}, kind=109)'))
check("3a via on the Key",
      same(KEYS, 'do.link(src="record", dst=BYSTRIPE(copy(record.customer)), kind=109)',
           'do.link(src="record", dst={"key": copy(record.customer), "space": seed("t:group"), "prefix": "account_by_stripe", "via": "account"}, kind=109)'))
check("3b nested inside a dict value (the syntax tree: an account in_ compiles only with the core's account fill)",
      same(KEYS, tree_only=True, short= 'do.create(in_={"account": "m", "of": ACCOUNT(copy(fact.body.user), via="person")}, key=CHARGE("x"), body={"kind": "X"})',
           written='do.create(in_={"account": "m", "of": {"key": copy(fact.body.user), "space": seed("t:group"), "prefix": "account", "via": "person"}}, key={"key": "x", "space": seed("t:group"), "prefix": "charge"}, body={"kind": "X"})'))
check("3c by=own_identity(), on the Key or on the call: the identity the package's automations run as, as written out",
      same('VEXAUSER = Key("t:accounts", "account_by_user", via="person", by=own_identity())\n',
           'do.link(src="record", dst=VEXAUSER(copy(record.user)), kind=109)',
           'do.link(src="record", dst={"key": copy(record.user), "space": seed("t:accounts"), "prefix": "account_by_user", "via": "person", "by": own_identity()}, kind=109)')
      and same(KEYS, 'do.link(src="record", dst=ACCOUNT(copy(record.user), via="person", by=own_identity()), kind=109)',
               'do.link(src="record", dst={"key": copy(record.user), "space": seed("t:group"), "prefix": "account", "via": "person", "by": own_identity()}, kind=109)')
      and body_of(load('do.link(src="record", dst=ACCOUNT(copy(record.user), via="person", by=own_identity()), kind=109)', KEYS))[0]["dst"]["by"] == "@identity:automations:t")
BARE = ('"""t"""\nfrom pkg import Package, Automation, do, fact_on, Key\n' + KEYS
        + (AUTO % 'do.set_field(on=CHARGE("x"), field="a", value="b")').replace('seed("operator:concern/t")', '"@seed:operator:concern/t"') + TAIL)
check("4 a package with Keys and no seed() of its own needs no seed import", body_of(read_package("t", {"package.py": BARE.encode()}))
      == [{"action": "set_field", "on": {"key": "x", "space": "@seed:t:group", "prefix": "charge"}, "field": "a", "value": "b"}])
check("4a a Key line is no named list", load('do.set_field(on=CHARGE("x"), field="a", value="b")', KEYS).lists == {})

def refused(steps, keys=KEYS, imports=", Key"):
    try: body_of(load(steps, keys, imports)); return False
    except Refused: return True
OK = 'do.set_field(on=CHARGE("x"), field="a", value="b")'
check("5 Key used without importing it: refused", refused(OK, imports=""))
check("5a a Key's group key and prefix are text, two of them; only via and by besides",
      refused(OK, 'CHARGE = Key("t:group")\n') and refused(OK, 'CHARGE = Key("t:group", "charge", "x")\n')
      and refused(OK, 'CHARGE = Key("t:group", 3)\n') and refused(OK, 'CHARGE = Key("t:group", "")\n')
      and refused(OK, 'CHARGE = Key(seed("t:group"), "charge")\n') and refused(OK, 'CHARGE = Key("t:group", "charge", space="y")\n')
      and refused(OK, 'P = "t:group"\nCHARGE = Key(P, "charge")\n'))
check("5b only an UPPER_CASE name at the top level", refused(OK, 'charge = Key("t:group", "charge")\n'))
check("5c declared twice: refused", refused(OK, KEYS + 'CHARGE = Key("t:group", "other")\n'))
check("5d named as a list too, or as a class: refused",
      refused(OK, KEYS + 'CHARGE = ["a"]\n') and refused(OK, KEYS + 'class CHARGE(Automation):\n    """x"""\n'))
check("6 called with no value, two values or another keyword: refused",
      refused('do.set_field(on=CHARGE(), field="a", value="b")') and refused('do.set_field(on=CHARGE("x", "y"), field="a", value="b")')
      and refused('do.set_field(on=CHARGE("x", prefix="y"), field="a", value="b")'))
check("6a via said twice, on the Key and on the call: refused",
      refused('do.link(src="record", dst=BYSTRIPE(copy(record.c), via="other"), kind=109)'))
check("6b via or by that is no text: refused", refused('do.link(src="record", dst=ACCOUNT(copy(record.c), via=copy(record.v)), kind=109)'))
check("6e via may not be own_identity(), nor by another call: refused",
      refused('do.link(src="record", dst=ACCOUNT(copy(record.c), via=own_identity()), kind=109)')
      and refused('do.link(src="record", dst=ACCOUNT(copy(record.c), by=seed("x")), kind=109)'))
check("6c a Key named but not called: refused", refused('do.set_field(on=CHARGE, field="a", value="b")'))
check("6d Key(...) written in place, not at the top: refused (at compile)",
      refused('do.set_field(on=Key("t:group", "charge")("x"), field="a", value="b")'))
sys.exit(failed > 0)
