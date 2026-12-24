"""python3 installer/pkg/tests/fits_test.py (or python3 -m pytest installer/pkg/tests/fits_test.py) · does a record fit its Type, and the 10% gate"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401
from pkg.fits import fits, report, over_gate

T = {"kind": "Type", "name": "Meeting", "version": "2.0.0", "strict": True,
     "fields": {"title": {"required": True, "max": 10}, "status": {"values": ["planned", "held"]},
                "notes": {"shape": [{"text": {}, "by": {}}]}}}       # List(Note), as the compiler writes it


def test_loose_type_fits_everything():
    assert fits({"kind": "Meeting", "anything": 1}, dict(T, strict=False)) == []


def test_fits():
    assert fits({"kind": "Meeting", "title": "Standup", "status": "held", "notes": [{"text": "x"}]}, T) == []


def test_misfits_say_why():
    why = fits({"kind": "Meeting", "status": "maybe", "topic": "x", "notes": [{"txt": 1}]}, T)
    assert "title: required, missing" in why
    assert any(w.startswith("status:") for w in why)
    assert "topic: not a field of Meeting" in why
    assert "notes[0]: undeclared txt" in why
    assert fits({"kind": "Meeting", "title": "a very long title"}, T) == ["title: 17 characters, at most 10"]


def test_report_and_gate():
    ns = [{"id": str(i), "body": {"kind": "Meeting", "title": "ok"}} for i in range(8)] + \
         [{"id": "x", "body": {"kind": "Meeting"}}, {"id": "y", "body": {"kind": "Meeting", "title": "ok", "old": 1}}]
    r = report([T, {"name": "Card"}], lambda k: ns)
    assert list(r) == ["Meeting"]
    assert (r["Meeting"]["nodes"], r["Meeting"]["misfit"], r["Meeting"]["share"]) == (10, 2, 0.2)
    assert over_gate(r) == ["Meeting"]


if __name__ == "__main__":   # python3 <this file> runs every test_ here without pytest (gates.yml installs no pytest)
    _failed = 0
    for _name, _test in [(n, t) for n, t in sorted(globals().items()) if n.startswith("test_") and callable(t)]:
        try:
            _test(); print("ok  ", _name)
        except AssertionError as e:
            _failed += 1; print("FAIL", _name, e)
    sys.exit(1 if _failed else 0)
