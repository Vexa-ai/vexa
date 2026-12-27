# Packages

Packages that turn an empty brain into something a person can open and use. They stand beside the Core as any
client does: the installer reads this folder and writes records through the brain's own API, and nothing in the brain imports
or names them.

| Folder | Package | What it holds |
| --- | --- | --- |
| [`base/`](base/README.md) | Base | the words packages share: links between records, who may see them, the record an install leaves |
| [`shell/`](shell/README.md) | Shell | what people see: a sidebar from the installed packages, lists, one page per record, and the components a page may name |
| [`starter/`](starter/README.md) | Starter | the small way to begin: meetings, people, companies and deals, their types, pages and tools |
| [`people/`](people/README.md), [`calls/`](calls/README.md), [`jobs/`](jobs/README.md), [`wiki/`](wiki/README.md), [`meetings/`](meetings/README.md) | People, Calls, Jobs, Wiki, Meetings | the full way: the same subjects in depth, with agents' work, a wiki, and calls that come from the meetings service |
| [`sales/`](sales/README.md), [`support/`](support/README.md), [`hiring/`](hiring/README.md) | Sales, Support, Hiring | desks on People: deals, tickets and candidates, each a package alone beside People and Jobs |
| [`tests/`](tests/README.md) | | the packages together, and on a real brain made for the test |

A package names the ones it uses, and uses only those: Starter uses Shell and Base, Shell uses Base, Base uses none. The order of
an install follows from that. People and Calls declare types that Starter declares too, so a brain takes Starter or them, never both. `README.md` and `tests/` are never part of what is installed.

## Install

Installing is the operator's work, and a tool that signs in acts as an ordinary person, whoever signs in. So the installer is
given a token that names the operator: the id that the brain's own install printed, signed with the private half of the key pair
whose public half the brain runs with (`BRAIN_PUBKEY`). The brain holds what the packages need from the start; nothing else is
prepared.

Run this at the top of the repository, with the packages of `brain/core/api/requirements.txt` installed, `SIGNER_KEY` naming
the private key's file and `OPERATOR_ID` the operator's id:

```bash
export PKG_PACKAGES="$PWD/brain/packages" PYTHONPATH="$PWD/brain/installer"
export VEXA_PKG_BASE="$(git rev-parse HEAD)"               # in a git clone: the commit you checked out
(umask 077; PYTHONPATH="$PWD/brain" python3 -m core.api.request.caller_tokens issue "$SIGNER_KEY" "$OPERATOR_ID" > "$HOME/operator.token")
python3 -m pkg try install --brain https://brain.example.com --token-file "$HOME/operator.token" base shell starter
python3 -m pkg install --brain https://brain.example.com --token-file "$HOME/operator.token" base shell starter
```

`try` says what would change and for whom, and writes nothing. `install` says it again and writes it: every package named, or none.

These commands are for a brain without Starter: on one that the one-command install made, Starter is there already and People
and Calls are refused beside it, so name the full way with `BRAIN_PACKAGES` before that install instead ([`../README.md`](../README.md)).
For the full way here, name `base shell jobs people calls wiki` in both commands instead. Meetings needs a credential broker beside
the brain; without one its install is refused, and without Meetings Calls' `extract_records`, which sends in a call recorded
elsewhere, is refused too. People, Calls and the desks are then used signed in, each person in their own account, which a person
of another account sees none of until they share it; the operator's token is for installing, not for making records. On a brain
that runs already, whoever is signed in signs in once more after the install, so that their own account gets what it declares.

The token is a credential and lasts an hour: delete the file when the install is done.

Then open the brain's address and sign in.

To write your own package, copy `starter` under a new name, change it and install it.
Its lists appear in the sidebar at the next load of the page.
In a released copy without git, a changed or added file is refused: copy the whole `packages` folder to a place outside the copy,
work there and point `PKG_PACKAGES` at it.

## A field of your own on another package's type

A package does not change another package's type. Keep the field on a record of your own, one for each of theirs, and show it on their
list and page. This is a whole package, `terms/package.py`: a credit limit on every company.

```python
"""Terms: a credit limit on each company."""
from base import About, Filed, TheGroup
from pkg import Access, Collection, Columns, Field, Node, Package, PagePart, Ref, Tool, arg, at, do, each, it, keyed, links, ui, view
from starter import Companies, Company


class Kept(Collection):
    """Where the terms lie: every group keeps its own."""
    each = True


class CompanyTerms(Node):
    """What was agreed with one company."""
    company = Ref(Company, required=True)
    credit_limit = Field(number=True, min=0)
    access = Access(see=TheGroup, change=TheGroup)


class StartTerms(Tool):
    """Keep a group's terms for a company. Look for them with find first: a second call finds only the ones you started yourself."""
    company = Ref(Company, required=True)
    group = Field(max=36, required=True, note="the id of the group whose members see and change them")
    credit_limit = Field(number=True, min=0, required=True)
    steps = [do.create(as_="terms", key=keyed(arg.company, arg.group),
                       body={"kind": "CompanyTerms", "company": arg.company, "credit_limit": arg.credit_limit}),
             do.link(Filed, frm="terms", to="@seed:collection:terms/kept", at=arg.group),
             do.link(About, frm="terms", to=arg.company)]


class SetCreditLimit(Tool):
    """Change the credit limit of the open terms."""
    on = CompanyTerms
    credit_limit = Field(number=True, min=0, required=True)
    steps = [do.edit(on=it, set={"credit_limit": arg.credit_limit})]


class CreditColumn(Columns):
    """The limit, beside each company in the list."""
    entry = Companies
    joined = {"kind": "CompanyTerms", "by": "company", "match": "id",
              "columns": [{"key": "credit_limit", "label": "Credit limit", "field": "credit_limit", "as": "number"}]}


class CreditSection(PagePart):
    """The limit, on the company's page."""
    on = Company
    terms = each(links(it, About, dir="in", kind=CompanyTerms), key=at.id, name=at.body.credit_limit)
    kids = [ui.section(title="Terms", kids=[ui.refs(items=view.terms, empty="No terms yet")])]


package = Package("Terms", "1.0.0", uses={"Base": "^1.0", "Shell": "^3.0", "Starter": "^1.0"})
```

The other package is not touched, and `end` of yours leaves its records as they were. The company itself is seen by whoever could see
it before: your record gives nobody sight of it.

## Try a package alone

With no brain, no key and no network. The brain and every outside service are stand-ins. From `brain/installer/`:

```bash
python3 alone.py starter             # installs it with what it uses, works out its pages, runs its tools
python3 alone.py --page starter      # the same records on a plain page: http://127.0.0.1:8931/panel
```

What to try is data, in the package's own `tests/alone.json`:

| Part | What it says | For example |
|---|---|---|
| `records` | records people already have, by a short name (these examples are Starter's) | `"pilot": {"kind": "Deal", "name": "Larkfield pilot", "stage": "open"}` |
| `links` | links between them: from, the link's code, to | `["pilot", 103, "larkfield"]` |
| `outside` | what an outside service answers to a call | `"meetings.list": {"meetings": [...]}` |
| `pages` | what a record's page must read, field by field | `"pilot": {"companies": [{"key": "larkfield", ...}]}` |
| `tools` | a tool, who calls it, on which open record, with what; then what it leaves | below |

```json
{"as": "priya", "on": "pilot", "tool": "win_pipeline", "with": {}, "leaves": {"kind": "Deal", "stage": "won"}}
```

`existing` says whether the record was there already; `asks` says which outside call the tool must make; `"@connect_meetings"`
is the record an earlier tool in the list made. Pages are read before the tools run. A call to the outside that has no answer
in `outside` is refused, so nothing is called that nobody wrote down.

What this cannot show is who may see a record. That is proved on a real brain ([`tests/`](tests/README.md)).

## Check a change

From the top of the repository:

```bash
python3 brain/packages/tests/test_packages.py               # Starter's three, the full seven, and the installer's test packages
python3 brain/installer/alone.py base shell starter         # each package's own tests/alone.json
python3 brain/installer/alone.py base shell jobs people sales support hiring   # the desks, on People
python3 brain/packages/shell/tests/layers_test.py           # the Shell alone draws; its ui files write no word or colour, each comes from its declarations
node brain/packages/shell/tests/compose_test.js             # a page checked and drawn; every *_test.js there runs like this
python3 brain/packages/tests/test_on_a_real_brain.py        # the install above on a new brain, then every tool; needs PostgreSQL
```
