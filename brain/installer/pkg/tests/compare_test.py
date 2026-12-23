"""python3 installer/pkg/tests/compare_test.py (or python3 -m pytest installer/pkg/tests/compare_test.py) · the empty brain from main against production, record by record"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401
from pkg.compare import compare


def test_same_diff_and_one_side():
    a = {"type:Card": {"kind": "Type", "version": "1.0.9"}, "tool:x": {"kind": "Tool"}, "type:New": {"kind": "Type"}}
    b = {"type:Card": {"kind": "Type", "version": "1.0.8"}, "tool:x": {"kind": "Tool"}}
    lines = compare(a, b, [("Setup", "Base", "1000001")])
    assert ("same", "tool:x", "") in lines
    assert ("DIFF", "type:Card", "version") in lines
    assert ("only-A", "type:New", "") in lines
    assert ("only-B", "Setup Base", "1000001") in lines


def test_a_key_only_prod_has_is_a_diff():
    assert compare({}, {"kind:Job": {"kind": "Kind"}}, []) == [("DIFF", "kind:Job", "on B at main's key, not made in A")]


def test_nothing_differs():
    assert {s for s, _, _ in compare({"k": {"a": 1}}, {"k": {"a": 1}}, [])} == {"same"}


if __name__ == "__main__":   # python3 <this file> runs every test_ here without pytest (gates.yml installs no pytest)
    _failed = 0
    for _name, _test in [(n, t) for n, t in sorted(globals().items()) if n.startswith("test_") and callable(t)]:
        try:
            _test(); print("ok  ", _name)
        except AssertionError as e:
            _failed += 1; print("FAIL", _name, e)
    sys.exit(1 if _failed else 0)
