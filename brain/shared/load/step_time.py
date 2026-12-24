"""How long one step of the schema takes on a filled brain, while nobody else uses it; every try is rolled back.

    step_time.py <folder of a stopped database> <step.sql> [--set name=value]...

Cold: nothing of the database in its own memory or in the cache of files. Warm: the same again at once.
"""
import argparse
import os
import sys
import tempfile
import time

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "same_answer"))
import psycopg
import run
from brains import Server
from old_records import forgotten

SIZES = """SELECT count(*) AS records, sum(octet_length(body))::bigint AS bytes_of_text, pg_table_size('node') AS table_on_disk,
           pg_database_size(current_database()) AS database_on_disk, max(octet_length(body)) AS longest FROM node"""


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("data")
    ask.add_argument("step")
    ask.add_argument("--set", **run.SET)
    said = ask.parse_args()
    with open(said.step) as f:
        step = f.read()
    with tempfile.TemporaryDirectory(dir="/out" if os.path.isdir("/out") else None) as folder:
        for turn in range(2):
            at = "%s/%d" % (folder, turn)
            os.mkdir(at)
            server = Server(at, run.settings(said.set), said.data if turn == 0 else "%s/0/pg" % folder)
            try:
                with psycopg.connect("host=127.0.0.1 port=%d user=owner dbname=brain" % server.port, autocommit=True) as c:
                    if turn == 0:
                        found = c.execute(SIZES)
                        print(dict(zip([d.name for d in found.description], found.fetchone())), flush=True)
                    for how in ("cold", "warm"):
                        if how == "cold":
                            c.execute("CHECKPOINT")
                            forgotten(at + "/pg")
                        begun = time.perf_counter()
                        with c.transaction(force_rollback=True):
                            c.execute(step)
                            print("%s: %.1f s" % (how, time.perf_counter() - begun), flush=True)
            finally:
                server.close()


main()
