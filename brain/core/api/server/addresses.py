"""Every address there is, who may come to it, and what answers it. What is not here is refused; there is no other way in.

A line without its «who» stops the start. shared/checks compares the lines with shared/contracts/api, and what is for the inside only with edge.
Who may see and change what is not decided here: that is the database's.
"""

import re
from typing import Callable, NamedTuple

from core.api.request.forms import Request
from core.api.request.refusal import Refusal
from core.api.server import at_api, at_guests, at_v1, broker_today, confirm, pages, published, ready, room
from core.api.server.caller import AGENT, ANY_BROWSER, ANYONE, BROKER, BROWSER, BY_CODE, INSTALLER, JOB, MACHINE, PROGRAM, SIGNED_IN

# Bytes of a request. JSON takes up to 32 times as much memory while it is worked at (places.py), a file 6 times: so of JSON less is taken at once. An install
# is one request for all its Packages.
SMALL, OF_CONFIRM, OF_JSON, OF_INSTALL, OF_A_FILE = 1000, 8000, 1_000_000, 4_000_000, 8 * 1024 * 1024     # as in core/sql/nodes/settings.sql#file_bytes.most


class Line(NamedTuple):
    site: str                       # "main", "page" for a page of a person, "published", "confirm"
    methods: tuple[str, ...]
    path: str                       # {name}: one part of the address; {page} and {file}: all that is left of it
    function: Callable
    who: tuple[str, ...]            # the words of caller.py
    inside: bool = False            # only from within: 404 to whoever came through edge
    most_bytes: int = OF_JSON       # from whoever showed a login or a key; from anybody else request.py takes less
    file: bool = False              # the body is a file, taken as it is, and no JSON
    page: bool = False              # opened in a browser: whoever is not signed in is sent there first, and comes back


GET, POST, PUT, DELETE = ("GET",), ("POST",), ("PUT",), ("DELETE",)
OPEN = (ANYONE,)
GUEST = (ANYONE, BROWSER, BY_CODE)          # signed in or not; what they may see hangs on the Site

ADDRESSES = (
    Line("main", GET, "/v1/whoami", at_v1.who_am_i, SIGNED_IN),
    Line("main", POST, "/v1/node", at_v1.make_node, SIGNED_IN),
    Line("main", GET, "/v1/node/{id}", at_v1.get_node, SIGNED_IN),
    Line("main", PUT, "/v1/node/{id}", at_v1.edit_node, SIGNED_IN),
    Line("main", GET, "/v1/node/{id}/rev/{rev}", at_v1.get_text_at, SIGNED_IN),
    Line("main", GET, "/v1/nodes", at_v1.get_nodes, SIGNED_IN),
    Line("main", POST, "/v1/link", at_v1.make_link, SIGNED_IN),
    Line("main", DELETE, "/v1/link", at_v1.end_link, SIGNED_IN),
    Line("main", POST, "/v1/fact", at_v1.add_fact, SIGNED_IN),
    Line("main", POST, "/v1/batch", at_v1.write_many, SIGNED_IN),
    Line("main", GET, "/v1/find", at_v1.find_nodes, SIGNED_IN),
    Line("main", GET, "/v1/walk", at_v1.walk_links, SIGNED_IN),
    Line("main", GET, "/v1/people", at_v1.get_people, SIGNED_IN),
    Line("main", GET, "/v1/waiting", at_v1.get_waiting, SIGNED_IN),
    Line("main", GET, "/v1/rights", at_v1.get_rights, SIGNED_IN),
    Line("main", GET, "/v1/tally", at_v1.get_tally, SIGNED_IN),
    Line("main", GET, "/v1/changes", at_v1.get_changes, SIGNED_IN),
    Line("main", GET, "/v1/bytes/{id}", at_v1.get_bytes, (*SIGNED_IN, PROGRAM, JOB, ANYONE)),
    Line("main", POST, "/v1/bytes", at_v1.put_bytes, SIGNED_IN, most_bytes=OF_A_FILE, file=True),
    Line("main", PUT, "/v1/bytes/{id}", at_v1.put_bytes, SIGNED_IN, most_bytes=OF_A_FILE, file=True),
    Line("main", POST, "/v1/install", at_v1.install, (*SIGNED_IN, INSTALLER), most_bytes=OF_INSTALL),
    Line("main", GET, "/v1/job", at_v1.waiting_jobs, (AGENT, PROGRAM)),
    Line("main", POST, "/v1/job", at_v1.take_job, (AGENT, PROGRAM)),
    Line("main", POST, "/v1/event", at_v1.event_came, (BROKER,), inside=True),
    Line("main", GET, "/v1/setting", at_v1.get_setting, SIGNED_IN),
    Line("main", POST, "/v1/setting", at_v1.set_setting, SIGNED_IN),
    Line("main", GET, "/v1/runs", at_v1.get_runs, ANY_BROWSER),
    Line("main", POST, "/v1/runs", at_v1.change_runs, ANY_BROWSER),
    Line("main", POST, "/v1/tool", at_v1.call_tool, ANY_BROWSER),
    Line("main", GET, "/v1/payer", at_v1.who_pays, ANY_BROWSER),
    Line("main", POST, "/v1/model", at_v1.ask_model, (JOB,), inside=True),
    Line("main", GET, "/v1/site", at_v1.read_site, (JOB,), inside=True),
    Line("main", POST, "/v1/sign", at_v1.do_signed, SIGNED_IN),
    Line("main", GET, "/v1/health", ready.health, OPEN),
    Line("main", POST, "/mcp", at_v1.mcp, (PROGRAM, JOB, MACHINE)),
    Line("main", GET, "/mcp", at_v1.mcp_live, (PROGRAM, JOB, MACHINE)),
    Line("main", POST, "/mcp/", at_v1.mcp, (PROGRAM, JOB, MACHINE)),      # as many programs were set up
    Line("main", GET, "/mcp/", at_v1.mcp_live, (PROGRAM, JOB, MACHINE)),

    # signing in
    Line("main", GET, "/api/auth/providers", at_api.services, OPEN),
    Line("main", ("GET", "POST"), "/api/auth/signin/{service}", at_api.sign_in, OPEN),
    Line("main", GET, "/api/auth/callback/own", at_api.own_app_came_back, ANY_BROWSER, page=True),
    Line("main", GET, "/api/auth/callback/{service}", at_api.came_back, OPEN),
    Line("main", POST, "/api/auth/signout", at_api.sign_out, ANY_BROWSER),
    Line("main", GET, "/api/auth/signins", at_api.my_ways_in, ANY_BROWSER),
    Line("main", POST, "/api/auth/signins", at_api.one_more_way, (BROWSER,)),
    Line("main", DELETE, "/api/auth/signins", at_api.end_way_in, (BROWSER,)),
    Line("main", POST, "/api/auth/pair/start", at_api.start_code, OPEN),
    Line("main", GET, "/api/auth/pair/wait", at_api.wait_for_code, OPEN),
    Line("main", ("GET", "POST"), "/approve", at_api.approve_page, (BROWSER,), page=True),
    Line("main", ("GET", "POST"), "/api/auth/link", at_api.open_link, OPEN),
    Line("main", GET, "/api/auth/delete", at_api.erase_state, ANY_BROWSER),
    Line("main", POST, "/api/auth/delete", at_api.ask_erase, (BROWSER,)),
    Line("main", POST, "/api/auth/delete/cancel", at_api.take_erase_back, ANY_BROWSER),
    Line("main", GET, "/api/auth/end", at_api.who_could_keep, (BROWSER,)),
    Line("main", POST, "/api/auth/end", at_api.end_my_account, (BROWSER,)),

    # programs a person lets in
    Line("main", GET, "/api/auth/programs", at_api.my_programs, ANY_BROWSER),
    Line("main", POST, "/api/auth/programs", at_api.program_works_in, ANY_BROWSER),
    Line("main", DELETE, "/api/auth/programs", at_api.end_program, ANY_BROWSER),
    Line("main", GET, "/.well-known/oauth-protected-resource", at_api.about_brain, OPEN),
    Line("main", GET, "/.well-known/oauth-protected-resource/mcp", at_api.about_brain, OPEN),
    Line("main", GET, "/.well-known/oauth-authorization-server", at_api.about_brain, OPEN),
    Line("main", GET, "/.well-known/oauth-authorization-server/api/oauth", at_api.about_brain, OPEN),
    Line("main", POST, "/api/oauth/register", at_api.register_program, OPEN),
    Line("main", GET, "/api/oauth/authorize", at_api.ask_person, (ANYONE, BROWSER)),
    Line("main", POST, "/api/oauth/consent", at_api.agreed, (BROWSER,)),
    Line("main", POST, "/api/oauth/token", at_api.give_tokens, OPEN),
    Line("main", POST, "/api/oauth/revoke", at_api.give_back_token, OPEN),

    # other services of a person
    Line("main", GET, "/connect/{id}", at_api.connect_page, (BROWSER,), page=True),
    Line("main", POST, "/connect/{id}", at_api.connect_pressed, (BROWSER,)),
    Line("main", GET, "/api/connections", at_api.my_connections, (BROWSER,)),
    Line("main", GET, "/api/connections/about/{node}/{name}", at_api.ask_about, (BROWSER,)),
    Line("main", GET, "/api/connections/play/{node}/{name}", at_api.play_about, (BROWSER,)),
    Line("main", POST, "/api/connections/{id}/disconnect", at_api.end_connection, (BROWSER,)),
    Line("main", POST, "/api/connections/{id}/ask/{name}", at_api.ask_service, (BROWSER,)),
    Line("main", GET, "/api/connections/{id}/stream/{name}", at_api.stream, (BROWSER,)),

    # a Site that was shared, and what its maker asks of it. A guest is whoever has the cookie of a link, or is signed in: at_guests.py finds that out
    Line("main", GET, "/shared/{site}", pages.shared, OPEN),
    Line("main", GET, "/shared/{site}/{at}", pages.shared, OPEN),
    Line("main", POST, "/shared/{site}/-/enter", at_guests.enter, OPEN),
    Line("main", GET, "/shared/{site}/-/page", at_guests.page, GUEST),
    Line("main", GET, "/shared/{site}/-/ask", at_guests.ask, GUEST),
    Line("main", GET, "/shared/{site}/-/about/{node}/{name}", at_guests.about, GUEST),
    Line("main", GET, "/shared/{site}/-/play/{node}/{name}", at_guests.play, GUEST),
    Line("main", GET, "/shared/{site}/-/picture/{id}", at_guests.picture, GUEST),
    Line("main", GET, "/shared/{site}/-/wait", at_guests.wait, GUEST),
    Line("main", GET, "/v1/site/{id}", at_guests.brings, SIGNED_IN),
    Line("main", GET, "/v1/site/{id}/key/{link}", at_guests.link_key, (BROWSER,)),

    # in links that are out already. They go when the log has named `moved` for a month no more
    Line("main", GET, "/panel/approve", at_api.moved, OPEN),
    Line("main", GET, "/panel/connect/{id}", at_api.moved, OPEN),

    # for the machine
    Line("main", GET, "/healthz", ready.healthz, OPEN, inside=True),
    Line("main", GET, "/readyz", ready.readyz, OPEN, inside=True),

    Line("main", GET, "/", pages.page_at, OPEN, page=True),
    Line("main", GET, "/{page}", pages.page_at, OPEN, page=True),              # last: whatever a Package named

    # the port for pages: a page of a person on a host of its own, and the sites that were published
    Line("page", GET, "/", room.room, OPEN, most_bytes=SMALL),
    Line("published", GET, "/.well-known/vexa-host", published.is_ours, OPEN, inside=True, most_bytes=SMALL),
    Line("published", GET, "/{file}", published.published_site, OPEN, most_bytes=SMALL),

    # the host of the confirm page
    Line("confirm", GET, "/r/{id}", confirm.show, (BROWSER,), most_bytes=OF_CONFIRM, page=True),
    Line("confirm", POST, "/v1/confirm", confirm.press, (BROWSER,), most_bytes=OF_CONFIRM),
    Line("confirm", ("GET", "POST"), "/api/auth/signin/{service}", at_api.sign_in, OPEN, most_bytes=OF_CONFIRM),
    Line("confirm", GET, "/api/auth/callback/{service}", at_api.came_back, OPEN, most_bytes=OF_CONFIRM),
    Line("confirm", ("GET", "POST"), "/api/auth/link", at_api.open_link, OPEN, most_bytes=OF_CONFIRM),
    Line("confirm", POST, "/api/auth/signout", at_api.sign_out, (BROWSER,), most_bytes=OF_CONFIRM),
)

# The corner of the Broker of today: a key of the kind «broker» is looked up here and nowhere else. It goes together with broker_today.py.
FOR_BROKER = (
    Line("main", GET, "/v1/node/{id}", broker_today.node_for_broker, (BROKER,), inside=True),
    Line("main", GET, "/v1/may-use/{id}", broker_today.may_use, (BROKER,), inside=True),
    Line("main", GET, "/v1/walk", broker_today.walk_for_broker, (BROKER,), inside=True),
    Line("main", GET, "/v1/health", broker_today.health_for_broker, (BROKER,), inside=True),
    Line("main", POST, "/v1/fact", broker_today.fact_from_broker, (BROKER,), inside=True),
    *(line for line in ADDRESSES if BROKER in line.who),
)


def line_for(request: Request, by_broker: bool = False) -> tuple[Line, dict[str, str]]:
    """The line of this address, and what stood in its {}. 404 when there is none; 405 when it is there by another method."""
    site, other_way = _site_of(request), False
    for form, line in BY_BROKER if by_broker else BY_SITE[site]:
        found = form.fullmatch(request.path)
        if not found: continue
        if line.inside and not request.inside: break            # and it is not asked whether a Package has a page of this name
        if request.method in line.methods: return line, found.groupdict()
        other_way = other_way or not line.path.endswith(ALL_THAT_IS_LEFT)
    if other_way: raise Refusal(405, "not_this_way", "This address is there, but not by %s." % request.method)
    raise Refusal(404, "not_found", "There is no such address.")


def _site_of(request):
    """On the port for pages the host says which it is."""
    if request.site != "pages": return request.site
    return "page" if room.is_room(request.host) else "published"


ALL_THAT_IS_LEFT = ("/{page}", "/{file}")


def _form(path):
    """{name} takes a part as it was sent: what is written in per cent signs is no id and no name. No Package gets an address under /v1/ or /api/."""
    path = path.replace(".", r"\.").replace("{page}", "(?!v1/|api/).+").replace("{file}", ".*")
    return re.compile(re.sub(r"\{(\w+)\}", r"(?P<\1>[A-Za-z0-9._~-]{1,200})", path), re.S)


def _forms(lines):
    for line in lines:
        if not line.who: raise SystemExit("the address %s does not say who may come" % line.path)
    return [(_form(line.path), line) for line in lines]


BY_SITE = {site: _forms([line for line in ADDRESSES if line.site == site]) for site in ("main", "page", "published", "confirm")}
BY_BROKER = _forms(FOR_BROKER)
