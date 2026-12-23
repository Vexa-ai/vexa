"""F11 (b) · an upgrade leaves the old version behind (lifecycle-as-built § 3 F11), the `uses` half; F11 (a) is 47_lc_f11a_upgrade.py.
  (b) a group installs a Release by a `uses` (121) link (base/types/Release.json:67; Install.json:309); moving that link to the
      new Release when the Install is Applied "is described but not done by any automation yet" (Install.json:311): no automation
      in packages/ ends or moves a `uses` link, so the old link stays (I1, I2).
A scan of packages/*/automations at this commit; no database. Expected to FAIL today."""
import glob, os
from lc import *
import sys; sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)

C = Checks(); numbers = {}

# (b) every automation step in packages/ that writes or ends a link: does any move a group's `uses` (121) link?
steps = []
for f in sorted(glob.glob(os.path.join(seed_root(), "*", "automations", "*.json"))):
    if f.endswith(".seed.json"): continue
    for s in json.load(open(f)).get("steps", []):
        if s.get("action") in ("link", "unlink"): steps.append((os.path.relpath(f, REPO), s.get("action"), s.get("kind"), s.get("link")))
moves = [s for s in steps if "uses" in (str(s[2]), str(s[3])) or "121" in (str(s[2]), str(s[3]))]
unlinks = [s for s in steps if s[1] == "unlink"]
C.add("F11 (b): some automation moves a group's `uses` (121) link from the old Release to the new one on Applied",
      moves != [] and any(s[1] == "unlink" for s in moves),
      num(">= 1 automation step that ends the old uses link", "%d link steps in packages/, %d of them on kind uses/121, %d unlink steps at all" % (len(steps), len(moves), len(unlinks))))
numbers.update(link_steps=len(steps), uses_steps=len(moves), unlink_steps=len(unlinks))

finish("47_lc_f11b_upgrade", C, "F11 (b): an upgrade leaves the old version's uses link", numbers,
       "a scan of packages/*/automations at this commit")
