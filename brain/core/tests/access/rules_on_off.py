"""The list of classes whose write rules decide. Where the operators have their group no session changes it, not even an operator's: whoever
runs the database does."""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "loading"))
from lib import *
import api_may

C = Checks()
w, n = api_may.world()
off = "SELECT core_write_enforce_off(%s, %s)"; on = "SELECT core_setting_set('write_rules_enforce', %s)"
listed = lambda: w.one("SELECT (SELECT value FROM core_setting WHERE key = 'write_rules_enforce')")

for who in ("anna", "olga"):
    r = w.act(n[who], on, ('["plain"]',)); C.add("1 %s sets nothing" % who, r.startswith("refused"), r)
    r = w.act(n[who], off, (["plain"], "because")); C.add("1 %s takes no class off" % who, r.startswith("refused"), r)
C.add("1 and nothing is written", not listed() and not w.one("SELECT count(*) FROM fact WHERE source = 'core:write-rules'"), listed())
w.su.execute("INSERT INTO core_setting (key, value) VALUES ('write_rules_enforce', '[\"plain\"]') ON CONFLICT (key) DO UPDATE SET value = excluded.value")
C.add("2 whoever runs the database sets the list", listed() == ["plain"], listed())
C.add("2 and a session still changes nothing", w.act(n["olga"], off, (["plain"], "because")).startswith("refused") and listed() == ["plain"], listed())
finish("rules_on_off", C, "only whoever runs the database says which classes of session the write rules refuse")
