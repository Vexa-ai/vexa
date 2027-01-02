"""What a guest of a Site asks, and what its maker asks about it: each question is read here and handed to core/api/guests."""

from core.api.guests import answers, maker, who
from core.api.request.forms import Page
from core.api.server.answer import lines_or_file, said
from core.api.server.arguments import body_of, need, query_of, start_of
from core.api.server.pages import FOR_A_GUEST


# ---- a guest -------------------------------------------------------------------------------------------------------------------

def enter(asked):
    """* The key of a link, once. From then on their browser has the cookie."""
    cookie = who.enter(asked.host, asked.request, asked.parts["site"], *need(body_of(asked, "key"), "key"))
    return _quiet(said({"in": True}, cookies=(cookie,)))


def page(asked): return _quiet(said(answers.page(_guest(asked), query_of(asked, "at").get("at", ""))))


def ask(asked):
    how = query_of(asked, "at name")
    return _quiet(said(answers.ask(_guest(asked), how.get("at", ""), *need(how, "name"))))


def about(asked):
    how = query_of(asked, values="after limit")
    return _quiet(said(answers.about(_guest(asked), asked.parts["node"], asked.parts["name"], how.get("after"), how.get("limit"))))


def play(asked):
    how = query_of(asked, "file", values="start")
    return _quiet(lines_or_file(answers.play(_guest(asked), asked.parts["node"], asked.parts["name"], start_of(asked, how), how.get("file"))))


def picture(asked):
    file = answers.picture(_guest(asked), asked.parts["id"])
    return _quiet(file._replace(headers={**(file.headers or {}), "Content-Security-Policy": "sandbox", "Cross-Origin-Resource-Policy": "same-origin"}))


def wait(asked):
    given = answers.wait(_guest(asked), query_of(asked, "since").get("since"))
    return _quiet(said(given)) if isinstance(given, dict) else given.then(lambda what: _quiet(said(what)))


def _guest(asked): return who.guest_of(asked.host, asked.request, asked.parts["site"], asked.login)


def _quiet(page: Page) -> Page: return page._replace(headers={**(page.headers or {}), **FOR_A_GUEST})


# ---- its maker -----------------------------------------------------------------------------------------------------------------

def brings(asked): return maker.brings(asked.caller, asked.parts["id"], query_of(asked, lists="ids").get("ids"))


def link_key(asked): return who.key_of(asked.caller, asked.parts["id"], asked.parts["link"])
