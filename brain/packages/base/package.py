"""Base · the least every package above the core shares.

One section per aspect every layer manages: Shape, Access, Behaviour, View, Tools, Change. A thing is here only if it must
mean the same in every package; anything one package needs lives in that package. Each layer is minimal: this one most of all."""
from pkg import Package, LinkKind
from .models import named, facts, group_note, shapes, view_words, installed
from .tools import whoami, next_step_for_us
from .setup import access, groups

# ── Shape · what can exist ─────────────────────────────────────────────────────────────────────────────────────────────
# Links. A link of code 100 or more passes no access and carries no end. Only the core's own `in` passes a whole's sight to
# its parts, and only its `owned_by` carries an end, so a part is linked by both. A link's code is one number for every package,
# so Base keeps each link more than one package may use, also those that only packages outside this repository use.
class About(LinkKind): code = 103            # what a record concerns, any number of records
class PartOf(LinkKind):                      # a part of a whole: seen by who sees the whole, and gone when it goes
    core = ["in", "owned_by"]
class Filed(LinkKind):                       # filed into a Collection: seen by who sees the Collection; ends with nothing
    core = ["in"]
class In(LinkKind): code = 133               # membership of a Collection, with dates as facts; passes nothing
class Supersedes(LinkKind): code = 113       # rebuilt from substrate, and replaces it
class With(LinkKind): code = 134             # a party to it; passes nothing
class WorksAt(LinkKind): code = 102          # a person works at an organisation; passes nothing
class Owes(LinkKind): code = 150             # an action point to the person who owes it: their page lists it; passes nothing
class Attended(LinkKind): code = 105         # a person was in a call; passes nothing
class Parent(LinkKind): code = 151           # a record to the one above it in a tree (an Agent to the Agent it works for); passes nothing
class RunBy(LinkKind): code = 160            # a thing to the organisation or person that runs or makes it (a protocol: the body that keeps it); passes nothing
class NextTo(LinkKind): code = 161           # a thing to a peer it sits beside (a protocol: another protocol named beside it); passes nothing
class Within(LinkKind): code = 162           # a thing to a broader thing it is part of (a protocol: the field it serves); passes nothing, unlike PartOf
class BroughtUpBy(LinkKind): code = 163      # a thing to the person who raised it; passes nothing
class HiresUsFor(LinkKind): code = 164       # an organisation or person to the job it hires the owner's product for; passes nothing
class CountsIn(LinkKind): code = 109         # a record to the whole it counts toward; passes nothing
class LinksTo(LinkKind): code = 165          # a record that mentions another (a wiki article's [[link]]): its “what links here” is a walk of these, in; passes nothing
class Cites(LinkKind): code = 166            # a record to a source it cites (a call, a doc, an email, any record); the cited words are a fact on the citing record; passes nothing
class Advances(LinkKind): code = 167          # an action point to the option or goal it moves forward; passes nothing
class WorksIn(LinkKind): code = 168           # a record to a space it is worked on in, without being filed there: the space's members do not see it through this; passes nothing
class DecidedBy(LinkKind): code = 169         # a decision to the person who decides it; passes nothing
class Lifts(LinkKind): code = 170             # a record of one thing lifting another, to the one that lifts; passes nothing
class LiftsTo(LinkKind): code = 171           # a record of one thing lifting another, to the one lifted; passes nothing
class Fits(LinkKind): code = 172              # an option to an organisation it fits; passes nothing
class Serves(LinkKind): code = 173            # a piece of work to the one it unblocks; passes nothing
class Leads(LinkKind): code = 174             # a person leads an organisation; passes nothing
class ReportsTo(LinkKind): code = 175         # a person reports to another person; passes nothing
class HeadquarteredIn(LinkKind): code = 176   # an organisation to its headquarters country; passes nothing
class InIndustry(LinkKind): code = 177         # an organisation to an industry it is in; passes nothing
class InSector(LinkKind): code = 178           # an organisation to a sector it is in; passes nothing
class Publishes(LinkKind): code = 179          # a person or organisation to a public page of theirs; passes nothing
class TaggedWith(LinkKind): code = 180         # a person or organisation to a tag; passes nothing
class BasedIn(LinkKind): code = 181            # a person to the country they are based in; passes nothing
class Maintains(LinkKind): code = 182          # an organisation to a software repository it maintains; passes nothing

package = Package("Base", "1.9.0")
