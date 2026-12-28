"""A release is seen before it goes in, and goes in as it was seen (sql/packages/release/release.sql core_apply).
  a look writes nothing and answers a digest; the digest goes in once; sent again it writes nothing;
  a brain that changed since the look is refused; whoever is no operator is refused and nothing is written."""
from lib import *

C = Checks(); B = Brain("core_pkg_look_then_go"); w = B.w
nodes = lambda: w.one("SELECT count(*) FROM node")
rel = [release("Loop")]

before = nodes(); look = B.apply(rel, look=True)
C.add("a look answers what would change and a digest", isinstance(look, dict) and look.get("changes") and look.get("digest"), look)
C.add("a look writes nothing", nodes() == before, (before, nodes()))

went_in = B.apply(rel, digest=look["digest"])
C.add("what was looked at goes in", went(went_in), went_in)
C.add("its records stand, named by their keys", B.has("tool:loop/note"))

after = nodes(); again = B.apply(rel)
C.add("sent again it writes nothing", went(again) and not again.get("changes") and nodes() == after, again)

rel2 = [release("Loop", "1.0.1", field="text")]
look2 = B.apply(rel2, look=True)
B.w.run(B.op, "UPDATE node SET body = body, rev = rev + 1 WHERE id = %s", (B.id("tool:loop/note"),))
late = B.apply(rel2, digest=look2["digest"])
C.add("a record edited since the look: the release is refused", refused(late) or (isinstance(late, dict) and late.get("in_the_way")), late)

stranger = B.apply([release("Other")], me=B.ann)
C.add("a caller who is no operator is refused at «all»", refused(stranger), stranger)
C.add("and nothing of it is written", not B.has("setup:other/1.0.0"))

finish("release_look_then_go", C, "a release goes in as it was looked at, once, and only by the operator")
