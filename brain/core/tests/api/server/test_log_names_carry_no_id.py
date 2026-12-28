"""What the log and the counters name a call by: what it asks, never an id of a record (a person's ids stay out of logs). No database."""
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))
from core.api.server import counters

ID = "0190a000-0000-7000-8000-000000000001"
bad = []
for method, path, name in (("GET", "/v1/find", "find"), ("GET", "/v1/nodes", "get nodes"), ("POST", "/v1/apply", "apply"),
                           ("GET", "/v1/node/" + ID, "get node"), ("PUT", "/v1/node/" + ID, "edit node"), ("GET", "/v1/" + ID, "other"),
                           ("GET", "/readyz", "health"), ("POST", "/mcp", "mcp")):
    got = counters.call_name(method, path)
    if got != name or ID in got: bad.append((method, path, got))
print("log names: %s" % ("hold" if not bad else bad))
sys.exit(1 if bad else 0)
