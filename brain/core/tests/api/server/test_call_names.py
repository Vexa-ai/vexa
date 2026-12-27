"""The log names a call by what it asks (core/api/server/counters.py, call_name): a read of a list, of several records or of a sum, and an install,
each have a name of their own, and no name carries an id. No database."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api.server import counters
from core.tests import client

C = client.Checks()
ID = "0190a000-0000-7000-8000-000000000001"
for method, path, name in (
    ("GET", "/v1/find", "find"), ("GET", "/v1/nodes", "get nodes"), ("GET", "/v1/sum", "sum"), ("POST", "/v1/apply", "apply"),
    # and those that had one keep it
    ("GET", "/v1/node/" + ID, "get node"), ("GET", "/v1/node/%s/rev/2" % ID, "get revision"), ("POST", "/v1/node", "put node"), ("PUT", "/v1/node/" + ID, "edit node"),
    ("GET", "/v1/search", "search"), ("GET", "/v1/walk", "walk"), ("GET", "/v1/count", "count"), ("POST", "/v1/batch", "batch"), ("GET", "/v1/whoami", "whoami"),
    ("POST", "/v1/find", "other"), ("GET", "/v1/apply", "other"), ("GET", "/v1/" + ID, "other"), ("GET", "/panel", "web"), ("GET", "/readyz", "health"), ("POST", "/mcp", "mcp")):
    got = counters.call_name(method, path)
    C.add("%s %s is «%s»" % (method, path.replace(ID, "{id}"), name), got == name, got)
C.done("call names")
