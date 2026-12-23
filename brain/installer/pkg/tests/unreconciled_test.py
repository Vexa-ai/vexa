"""python3 installer/pkg/tests/unreconciled_test.py · fields a record holds that its Type does not declare, and a package's rules"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401
from pkg.fits import unreconciled
from pkg.load import check_rules, RULES_MAX, Refused
from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.corepath import packages_root

T = {"kind": "Type", "name": "Person", "fields": {"name": {}, "title": {}}}      # loose: no strict, every record live


def test_counts_records_with_undeclared_fields():
    nodes = [{"id": "a", "body": {"kind": "Person", "name": "A", "company": "Acme", "role": "CTO"}},
             {"id": "b", "body": {"kind": "Person", "name": "B", "title": "Director"}},
             {"id": "c", "body": {"kind": "Person", "name": "C", "company": "Beta", "seniority": ""}}]   # empty is no field
    rep = unreconciled([T], lambda kind: nodes)
    assert rep == {"Person": {"records": 2, "of": 3, "fields": {"company": 2, "role": 1}}}


def test_a_clean_kind_is_not_listed():
    assert unreconciled([T], lambda kind: [{"id": "a", "body": {"kind": "Person", "name": "A"}}]) == {}


def test_rules_are_plain_sentences_within_what_agents_see():
    check_rules(["Move each undeclared field when you touch the record"], "t")
    for bad in ([], [""], "one", ["x" * (RULES_MAX + 1)]):
        try:
            check_rules(bad, "t")
        except Refused:
            continue
        raise AssertionError("not refused: %r" % (bad,))


def test_people_setup_carries_its_rule_as_declares_rules():
    root = packages_root()
    setup = json.loads(compile_package(from_disk(root), "people")["setup.json"])
    assert setup["declares"]["rules"] and "unreconciled" in setup["declares"]["rules"][0]


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f(); print("ok", name)
