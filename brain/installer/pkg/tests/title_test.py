"""A Type's Meta title = ["<field>", ...] (pkg/compiler.py title_fields): what a record of it is called, the first of those fields
it holds, compiled into the Type body as title_fields. Lists and boxes read it before the record's kind, so a record is never
called "StripeCustomer".

    python3 installer/pkg/tests/title_test.py

1. Meta title compiles into title_fields, in its order; a field it names must be the Type's own text field, one to four, each once.
2. Every installed Type declares one. The Types that do not yet are listed below (UNTITLED) and printed on each run: the list may
   only shrink. A new Type without a title fails, and so does a Type in the list that has gained one (take it off the list).
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from pkg.compiler import compile_package                     # noqa: E402
from pkg.disk import from_disk                               # noqa: E402
from pkg.load import Refused                                 # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:600]))

real = from_disk(PACKAGES)

SAMPLE = '''"""Sample: one Type, called by its Meta title."""
from pkg import Field, Node, Package


class Thing(Node):
    """A thing."""
    name = Field(max=80)
    email = Field(max=254)
    count = Field(integer=True)
    tags = Field(max=40, many=True)

    class Meta:
        TITLE


package = Package("Sample", "1.0.0", uses={"Base": "^1.0"})
'''


def tree(title):
    extra = {"sample": {"package.py": SAMPLE.replace("TITLE", title).encode()}}
    def files_of(name):
        return extra[name] if name in extra else real(name)
    files_of.names = lambda: list(real.names()) + list(extra)
    return files_of


def compiled(title):
    try:
        return json.loads(compile_package(tree(title), "sample")["types/Thing.json"]), None
    except Refused as e:
        return None, str(e)


# ── 1. Meta title ─────────────────────────────────────────────────────────────────────────────────────────────────────────
t, why = compiled('title = ["name", "email"]')
check("1 Meta title compiles into title_fields, in its order", t is not None and t.get("title_fields") == ["name", "email"], why, t)
t, why = compiled("strict = True")
check("1 no Meta title: no title_fields", t is not None and "title_fields" not in t, why)
for bad, what in (('title = ["nope"]', "no field of it"), ('title = ["count"]', "no text field"), ('title = ["tags"]', "no text field"),
                  ('title = "name"', "a list"), ('title = []', "a list"), ('title = ["name", "name"]', "each once"),
                  ('title = ["name", "email", "name", "email", "name"]', "a list")):
    t, why = compiled(bad)
    check("1 refused: %s (%s)" % (bad, what), t is None and why is not None and what in why, why)


# ── 2. every installed Type declares one ──────────────────────────────────────────────────────────────────────────────────
# The Types without a title on 13 Dec 2026, when Meta title came in. Only shrinks: give one a title, then take it off here.
UNTITLED = {
    "AccountNote", "AccountRow", "AccountWeeks", "ActionPoint", "AgentJob", "AgentReadsMyCalls", "Article", "BillingAccount", "BotRequest",
    "Box", "Brief", "Category", "Company", "CompanyDomain", "Concern", "Connection", "Deal", "Doc", "Document", "EmailDomains",
    "EmailDraft", "EmailThread", "Inbound", "InboxTriage", "Installed", "Issue", "JobPractice", "JobRule", "KeyConnection", "ListRule",
    "Meeting", "NamedSource", "OAuthConnection", "Objective", "Page", "PanelPresence", "PastCall", "Person", "Picture", "Piece",
    "Policy", "PrivateNote", "Question", "RepositoryFigures", "RepositoryVisits", "Roll", "SavedList", "Section", "Session", "Space",
    "Statement", "Step", "Suggestion", "Task", "Ticket", "Topic", "Transcript", "UserJob", "VexaAccount", "VexaBot", "VexaUser",
    "ViewWords", "WorkPlan",
}

types, refused = {}, {}
for name in sorted(real.names()):
    try:
        out = compile_package(real, name)
    except Refused as e:
        refused[name] = str(e)[:200]
        continue
    for k, v in out.items():
        if k.startswith("types/") and not k.endswith(".seed.json"):
            b = json.loads(v if isinstance(v, str) else v.decode())
            types[b["name"]] = (name, b.get("title_fields"))

check("2 every package compiles", not refused, refused)
missing = sorted(t for t, (_, tf) in types.items() if not tf)
new = [t for t in missing if t not in UNTITLED]
gained = sorted(t for t in UNTITLED if t in types and types[t][1])
gone = sorted(t for t in UNTITLED if t not in types)
print("     %d of %d Types declare no title yet: %s" % (len(missing), len(types), ", ".join("%s (%s)" % (t, types[t][0]) for t in missing)))
check("2 a new Type declares its title (Meta title)", not new, new)
check("2 a Type that now has a title is off the UNTITLED list", not gained, gained)
check("2 the UNTITLED list names only Types that exist", not gone, gone)
check("2 Billing's StripeCustomer: name, else email, else its Stripe id", types.get("StripeCustomer", (None, None))[1] == ["name", "email", "stripe_customer"],
      types.get("StripeCustomer"))

print("%d failed" % failed if failed else "all pass")
sys.exit(1 if failed else 0)
