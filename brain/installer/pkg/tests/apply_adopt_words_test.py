"""python3 installer/pkg/tests/apply_adopt_words_test.py · apply's facts.adopted (core step 106), as pkg's words read it.

A record written before apply existed and taken into the manager's Setup by the core (core_apply_adoptable) is said in the
install's line, with words that name a filing and access, so the caller notes it and logs it for a later review. A core
before step 106 answers no adopted: read alike. Any other set of facts still stops, fail closed.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (makes `import pkg` work)
from pkg import hot

ROWS = []
def check(name, ok, detail=""):
    ROWS.append(ok); print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  · %s" % str(detail)[:300]), flush=True)


def facts(**more):
    f = {k: [] for k in hot.APPLY_STOPS}
    f.update(declarations={}, held_ids={}, writers=[], ops=[], adopted=[],
             access={"grants": [], "members": [], "filings": [], "outside": [], "unknown": [], "setup_changed_by": []})
    f.update(more)
    return f


check("nothing adopted: nothing said", hot.apply_words(facts()) == [], hot.apply_words(facts()))
said = hot.apply_words(facts(adopted=[{"key": "type:Roll", "id": "94b36e41", "kind": "Type", "rev": 5}]))
check("one adopted: said once, by its key", len(said) == 1 and "adopted" in said[0] and "type:Roll" in said[0], said)
check("its words name a filing and access (the install wrapper's ACCESS_WORDS: logged for the review after)",
      "filing" in said[0] and "access" in said[0], said)
said = hot.apply_words(facts(adopted=[{"key": "kind:Roll", "id": "66930393", "kind": "Kind", "rev": 2, "by": "setup", "setup": "s1"}]))
check("adopted on its Setup filing: said in full, with by setup and its Setup", len(said) == 1 and '"by": "setup"' in said[0]
      and '"setup": "s1"' in said[0] and '"key": "kind:Roll"' in said[0], said)
many = [{"key": "tool:delivery/t%02d" % i, "id": "x%02d" % i, "kind": "Tool", "rev": 1, "by": "setup", "setup": "s1"} for i in range(12)]
said = hot.apply_words(facts(adopted=many))
check("twelve adopted: every one in the line, none cut", len(said) == 1 and all(a["key"] in said[0] for a in many), said)
old = facts(); old.pop("adopted")
check("a core before step 106 (no adopted): read alike, nothing said", hot.apply_words(old) == [], hot.apply_words(old))
odd = facts(something_new=[1])
check("a fact not known still stops, fail closed", any("facts not as known" in w for w in hot.apply_words(odd)), hot.apply_words(odd))

print("%d of %d passed" % (sum(ROWS), len(ROWS)))
sys.exit(0 if all(ROWS) else 1)
