"""Who am I."""

import json

from core.api.nodes import settings
from core.api.nodes.find import ADDRESSES, find
from core.api.nodes.form import read_lines
from core.api.request.forms import ALL
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

# for_work: one to work in, or with such a one in it. Not so the one a person has for themselves. The two where the Broker reads what is theirs are no Groups of people, and not told.
GROUPS = """SELECT g AS id, core_may('decide', g) = 'yes' AS keeper, core_my_groups(above => g) <> '{}' AS for_work
              FROM unnest(%s::uuid[]) g CROSS JOIN core_groups_for_broker(%s) b
             WHERE (g = ANY (ARRAY[b.for_good, b.tried])) IS NOT TRUE ORDER BY g"""


def who_am_i(caller):
    """* My Account, the Groups I see, what I may do."""
    if caller.account is None:
        raise Refusal(401, "sign_in", "Nobody is signed in.")
    seen = _groups_seen(caller)
    settings.values(fresh=True)                               # asked for now: inside the reading no second one may be opened
    with as_caller(caller) as base:
        [(works_in,)] = base.execute("SELECT core_my_groups()")
        me = read_lines(base, [caller.account], {"body": True}).get(caller.account)
        groups = {row.id: row for row in base.execute(GROUPS, ([*seen, ALL], caller.judged))}
        [(closed,)] = base.execute("SELECT core_closed_groups(%s::uuid[])", ([*seen],))
        [(guest,)] = base.execute("SELECT core_is_guest(%s)", (caller.judged,))
        proved = next((row.address for row in base.execute(ADDRESSES, ([caller.account],))), None)
    keeps_all = groups.pop(ALL).keeper
    opens = ("scripts_for_others", "scripts_for_guests") if guest else ("scripts_for_others",)
    given = {"account": {"id": caller.account, "body": me and json.loads(me.body), "rev": me and me.rev, **({"address": proved} if proved else {})},
             "groups": [{"id": group.id, **_named(seen[group.id]), "closed": group.id in closed, "body": seen[group.id], "keeper": group.keeper, "for_work": group.for_work}
                        for group in groups.values()],
             "keeps_all": keeps_all, "group": _working_in(caller), "works_in": [group for group in works_in if group in groups], "fresh": caller.fresh,
             "runs_others": all(settings.value_of(one) is True for one in opens)}            # whether a page that somebody else made runs its script for me
    if caller.acts_for is not None:
        given["acts_for"] = caller.acts_for
    if caller.grant is not None:
        given["grant"] = caller.grant
    return given


def _groups_seen(caller):
    """{id: body} of every Group I see, but for «all»."""
    found, page = {}, {"next": None}
    while "next" in page:
        page = find(caller, kind="Group", after=page["next"], most=settings.value_of("page_most"))
        found.update((group["id"], group.get("body")) for group in page["nodes"] if group["id"] != ALL)
    return found


def _named(body): return {"name": str(body["name"])[:200]} if body and body.get("name") else {}


def _working_in(caller):
    """The Group I work in now. None: I am in none, or in several and did not say in which."""
    try:
        with as_caller(caller) as base:
            [(group,)] = base.execute("SELECT core_my_group()")
        return group
    except Refusal as refusal:
        if refusal.why == "which_group":
            return None
        raise
