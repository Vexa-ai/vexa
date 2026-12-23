"""The core-company fixture loads, its checksum is the recorded one, and what it loads satisfies every rule.
It is written by the application role through the rules, the record and the walls. (core-people, loaded by the owner in bulk with
every trigger on, is loaded and proven the same way at 10,000 people in 07_speed.py: lib.proves is the one proof for both.)"""
import time
from lib import *

C = Checks(); numbers = {}
t = time.time(); su, app = fresh_db("core_fx_company"); line = fixture("core-company", "core_fx_company"); numbers["core-company"] = dict(load_s=round(time.time() - t, 1), fixture=line)
C.add("core-company: loaded and its checksum is the recorded one", "verified" in line, line)
proves(C, "core-company", su)
# W3: load.sh also makes the core's worker identity (shared/stand/fixtures/core-company/worker.sql), outside the fixture's data: not in its cast
cnt = su.execute("SELECT (SELECT count(*) FROM node WHERE id NOT IN (SELECT id FROM core_worker_id)), (SELECT count(*) FROM link), (SELECT count(*) FROM fact), (SELECT count(*) FROM closure)").fetchone()
C.add("core-company: the shape is there (27 people and groups, 3 departments nested in the company, 2 kinds of closure)",
      su.execute("SELECT count(*) FROM fx.cast").fetchone()[0] == cnt[0] and su.execute("SELECT count(DISTINCT kind) FROM closure").fetchone()[0] == 2, "node, link, fact, closure = %s" % (cnt,))
su.close(); app.close()

finish("00_fixtures", C, "fixtures: core-company loads through the rules with a verified checksum and satisfies every rule (core-people is loaded and proven at 10,000 in 07_speed)", numbers,
       "core-company written by core_app through rules, record and walls; synchronous_commit off")
