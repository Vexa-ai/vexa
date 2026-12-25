"""core/api/stand-up.sh with docker stood in for: an own stand (STAND_NAME) keeps its own files and leaves the shared stand alone,
and a stand database's self-delete timer removes only the container it was set for.
Runs a copy of the script in a temporary root; nothing of a real stand is touched. Needs bash, GNU date and a temporary folder (TMPDIR) that allows running files.
  python3 core/tests/api/test_stand_up.py"""

import os
import shutil
import subprocess
import sys
import tempfile
import time

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client

C = client.Checks()
ROOT = tempfile.mkdtemp(prefix="stand-up-")
BIN, LOG = os.path.join(ROOT, "bin"), os.path.join(ROOT, "docker.log")
os.makedirs(os.path.join(ROOT, "core", "api")); os.makedirs(BIN); os.makedirs(os.path.join(ROOT, "results"))
shutil.copy(os.path.join(BRAIN, "core", "api", "stand-up.sh"), os.path.join(ROOT, "core", "api", "stand-up.sh"))
with open(os.path.join(BIN, "docker"), "w") as f:     # logs each call; `run` prints a new container id
    f.write('#!/bin/bash\necho "$*" >> %s\nif [ "$1" = run ]; then n=$(( $(cat %s/n 2>/dev/null || echo 0) + 1 )); echo $n > %s/n; echo id-$n; fi\nexit 0\n'
            % (LOG, ROOT, ROOT))
os.chmod(os.path.join(BIN, "docker"), 0o755)
ENV = dict(os.environ, PATH=BIN + ":" + os.environ["PATH"], STAND_NAME="x", PGPORT="18700", API_PORT="18701", WEBAPP_PORT="18702")


def stand(*a, **env): return subprocess.run(["bash", os.path.join(ROOT, "core", "api", "stand-up.sh")] + list(a), env=dict(ENV, **env),
                                             capture_output=True, text=True, timeout=60)


def alive(p): return p.poll() is None


shared = subprocess.Popen(["sleep", "300"])
with open(os.path.join(ROOT, "results", "api.pid"), "w") as f: f.write(str(shared.pid))
own = subprocess.Popen(["sleep", "300"])
os.makedirs(os.path.join(ROOT, "results", "core-state-1120-api-x"))
with open(os.path.join(ROOT, "results", "core-state-1120-api-x", "api.pid"), "w") as f: f.write(str(own.pid))
r = stand("down")
time.sleep(1)
C.add("an own stand's down ends its own API", r.returncode == 0 and not alive(own), (r.returncode, r.stderr))
C.add("and leaves the shared stand's API up", alive(shared))
for p in (shared, own):
    if alive(p): p.kill()

for stub in ("core/install.sh", "shared/stand/fixtures/core-company/load.sh"):   # what db runs after the container is up
    os.makedirs(os.path.dirname(os.path.join(ROOT, stub)), exist_ok=True)
    with open(os.path.join(ROOT, stub), "w") as f: f.write("#!/bin/bash\nexit 0\n")
    os.chmod(os.path.join(ROOT, stub), 0o755)
open(LOG, "w").close()
r1, r2 = stand("db", MAXLIFE="4"), stand("db", MAXLIFE="4")
time.sleep(6)
rm = [l.split()[-1] for l in open(LOG).read().splitlines() if l.startswith("rm -fv")]
C.add("db twice: each self-delete timer removes the container it made, by its id", r1.returncode == 0 and r2.returncode == 0
      and "id-1" in rm and "id-2" in rm, (r1.returncode, r2.returncode, r1.stderr[-300:], rm))
C.add("and only db itself removes a container by the stand's name, once before each start", rm.count("core-state-1120-api-x") == 2, rm)
shutil.rmtree(ROOT, ignore_errors=True)
C.done("stand-up")
