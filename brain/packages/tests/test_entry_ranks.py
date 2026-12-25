"""No two sidebar entries of the packages here stand under one section with one rank: the order of such a pair would rest on a
tie-break that no package states. Reads the views' source only. Run: python3 brain/packages/tests/test_entry_ranks.py"""
import ast
import glob
import os
import sys

PACKAGES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def entries():
    """[(under, rank, where)] of every class with both an `under` and a `rank`, in every package's views/"""
    found = []
    for path in sorted(glob.glob(os.path.join(PACKAGES, "*", "views", "*.py"))):
        for node in ast.parse(open(path, encoding="utf-8").read()).body:
            if not isinstance(node, ast.ClassDef):
                continue
            said = {target.id: one.value.value for one in node.body if isinstance(one, ast.Assign) and isinstance(one.value, ast.Constant)
                    for target in one.targets if isinstance(target, ast.Name)}
            if "under" in said and "rank" in said:
                found.append((said["under"], said["rank"], "%s:%s" % (os.path.relpath(path, PACKAGES), node.name)))
    return found


seen, ties = {}, []
for under, rank, where in entries():
    if (under, rank) in seen:
        ties.append("%s and %s both stand under %s at rank %s" % (seen[(under, rank)], where, under, rank))
    seen.setdefault((under, rank), where)
print("ok   no two entries share a section and a rank" if not ties else "FAIL " + "; ".join(ties))
sys.exit(1 if ties else 0)
