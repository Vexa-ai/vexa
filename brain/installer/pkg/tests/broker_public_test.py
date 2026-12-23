"""python3 installer/pkg/tests/broker_public_test.py · a keyless ("public") Connection is where the broker reads, as its own-key ones are.

The broker runs a Connection only from the running brain's Connections collection, and checks a public pin's caller by reading the
automation that asks for it. So a Connection with auth "none" is filed there, and the automation that requests it is seen by the
broker: see only, never change, and nothing else (19 Dec 2026: Trial20261217's trial-site read refused, undeclared_connection).
Feed is compiled with one keyless Connection and one automation that reads it; a person's Connection (Email) is unchanged.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES

from pkg.compiler import compile_package
from pkg.disk import from_disk

SOURCES = from_disk(PACKAGES, SAMPLES)
REAL = from_disk(PACKAGES)
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


PUBLIC = b'''class Site(Connection):
    """An example public site, read with no key."""
    name = "example-site"
    host = "example.com"
    auth = "none"
    calls = {"robots": {"method": "GET", "path": "/robots.txt", "money": False}}
    interval = 7200


class ReadSite(Automation):
    """the public site's robots.txt, keyless"""
    scope = Inbox
    trigger = every(3600)
    steps = [do.request(connection=Site, call="robots")]
    interval = 7200


'''
TOOLS = "# ── Tools".encode()


def with_public(folder):
    files = SOURCES(folder)
    if folder != "feed":
        return files
    source = files["package.py"]
    assert TOOLS in source
    return dict(files, **{"package.py": source.replace(TOOLS, PUBLIC + TOOLS, 1)})


feed = compile_package(with_public, "feed")
seed = lambda parts, path: json.loads(parts[path + ".seed.json"])

site = seed(feed, "connections/example-site.json")
check("public Connection: filed where the broker reads the Connections it runs", "@seed:operator:connections" in site["in"], site)
check("public Connection: seen by no one, changed only by the operator's group (no hook: the broker gets no change)",
      site["see"] == [] and site["change"] == ["@seed:operator:group"], site)
check("public Connection's caller: the broker sees the automation that requests it",
      seed(feed, "automations/read-site.json")["see"] == ["@broker"], seed(feed, "automations/read-site.json"))
check("public Connection's caller: and gets no change on it", "@broker" not in seed(feed, "automations/read-site.json").get("change", []))
check("an automation that asks for no broker call is not seen by the broker",
      seed(feed, "automations/item-arrives.json")["see"] == [], seed(feed, "automations/item-arrives.json"))
check("the service Connection is unchanged: filed for the broker, its automation and mapping seen",
      "@seed:operator:connections" in seed(feed, "connections/example-feed.json")["in"]
      and seed(feed, "automations/reconcile.json")["see"] == ["@broker"] and seed(feed, "mappings/feed-items.json")["see"] == ["@broker"])
plain = compile_package(SOURCES, "feed")
check("nothing else moves: every other part's seed is as it was without the public Connection",
      all(feed[p] == plain[p] for p in plain if p.endswith(".seed.json") and p != "release.json.seed.json"),
      [p for p in plain if p.endswith(".seed.json") and feed.get(p) != plain[p]])
check("the broker holds change nowhere new: only on a Connection with a hook",
      sorted(p for p in feed if p.endswith(".seed.json") and "@broker" in json.loads(feed[p]).get("change", []))
      == ["connections/example-feed.json.seed.json"])

# a person's Connection (Gmail, under the person's own Grant) is not run from the broker's collection, and its callers stay unseen
email = compile_package(REAL, "email")
gmail = seed(email, "connections/gmail-mailbox.json")
check("person Connection: not filed where the broker reads", "@seed:operator:connections" not in gmail.get("in", []), gmail)
check("person Connection: the broker sees none of its callers or mappings",
      not [p for p in email if p.endswith(".seed.json") and "@broker" in json.loads(email[p]).get("see", [])])

sys.exit(1 if failures else 0)
