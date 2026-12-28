"""The process says ready on a finished base and says nothing more to a stranger; asked to stop (SIGTERM), it ends at once with 0."""
import signal
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib

C = lib.Promises()
api = lib.Api("door_ready").__enter__()
st, a = api.call("GET", "/readyz")
C.add("ready on a finished base: 200, ok, and the steps as whole numbers", st == 200 and a.get("ok") is True and set(a) == {"ok", "schema", "compat_min", "code_step"}
      and all(type(a[k]) is int for k in ("schema", "compat_min", "code_step")), (st, a))
st, a = api.call("GET", "/ops/counters")
C.add("the process's own figures are not for a stranger", st in (401, 403, 404), (st, str(a)[:120]))
api.proc.send_signal(signal.SIGTERM)
api.until(lambda: api.proc.poll() is not None, 10, "the API ends after SIGTERM", may_end=True)
C.add("SIGTERM: ended with 0", api.proc.returncode == 0, api.proc.returncode)
api.__exit__()
C.done("ready and stops")
