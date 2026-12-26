"""The page and the documents that pair a device."""

import urllib.parse

from core.api.signin import attach
from core.api.signin import config
from core.api.signin import pair
from core.api.signin import session

PAIR_ERRORS = {"not_found": "That is not a code. A code is 8 letters and digits, like ABCD-EF23.",
               "attach_operator": "This is the install's own identity, which nobody signs in as, so no sign-in can be added to it.",
               "attach_kind": "That sign-in is of another kind than yours (open sign-up and the allow-list stay apart), so it cannot be added.",
               "fresh_required": "Adding a sign-in needs a fresh sign-in here. Sign in again, then type the code.",
               "already_approved": "This code was already approved.", "press_required": "This browser cannot approve a code. Sign in here first.",
               "paired_browser": "This browser was itself signed in with a code, so it cannot approve another. Use a browser you signed in to directly.",
               "not_authenticated": "Sign in here first.", "too_many": "Too many tries. Wait a few minutes.", "busy": "Could not do that right now. Try again in a moment."}


def pair_doc(cfg, h, inner, status=200):
    body = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Sign in another browser</title>"
            "<body style='font-family:system-ui;max-width:26rem;margin:4rem auto;padding:0 1rem;line-height:1.45'>"
            "<h1 style='font-size:1.3rem'>Sign in another browser</h1>%s<p style='margin-top:2rem'><a href='%s'>Back</a></p></body>" % (inner, config.LANDING))
    # Referrer-Policy same-origin, not OWN's no-referrer: under no-referrer a browser sends "Origin: null" on this form's own
    # post, and same_site_write refuses it
    return h.send(status, raw=body.encode(), ctype="text/html; charset=utf-8",
                  headers=[(k, "same-origin" if k == "Referrer-Policy" else v) for k, v in session.OWN])


def pair_form(err=None, code=""):
    import html as _h
    return ("<p>Type the code the other browser shows. Do not use a code someone sent you.</p>%s"
            "<form method=post><input type=hidden name=step value=look><input name=code required autocomplete=off spellcheck=false "
            "autocapitalize=characters placeholder='XXXX-XXXX' aria-label=Code value='%s' style='font:1.2rem ui-monospace,monospace;padding:.4rem;width:12rem'> "
            "<button type=submit>Continue</button></form>" % (("<p role=alert style='color:#b00'>%s</p>" % _h.escape(err)) if err else "", _h.escape(code)))


def pair_html(cfg, h, m, body):
    """the approve door with no script: GET the form (never filled from the link), POST step=look shows what approving does,
    POST step=approve gives the approval"""
    import html as _h
    me, d = pair.pair_approver(cfg, h)
    back = cfg["origin"] + config.signin_path() + "?" + urllib.parse.urlencode({"callbackUrl": "/panel/approve"})
    if not me:
        ways = "".join("<p><a href='%s'>Sign in with %s</a></p>" % (_h.escape(back.replace(config.signin_path(), config.signin_path(x), 1)), _h.escape(x.name)) for x in map(config.doors, config.every(cfg)))
        return pair_doc(cfg, h, "<p>%s</p>%s" % (_h.escape(PAIR_ERRORS.get(d, PAIR_ERRORS["press_required"])), ways))
    if m == "GET": return pair_doc(cfg, h, pair_form())
    code, step = (body.get("code") or [""])[0], (body.get("step") or [""])[0]
    if step == "approve":
        st, r = pair.pair_approve(cfg, h, code, me, d)
        if st != 200: return pair_doc(cfg, h, pair_form(PAIR_ERRORS.get(r, PAIR_ERRORS["busy"])))
        return pair_doc(cfg, h, "<p data-testid=pair-approved>Approved. The browser showing that code is signing in as <strong>%s</strong>.</p>"
                                 "<p><a href='/panel/approve'>Approve another</a></p>" % _h.escape(str(r["account"])))
    st, s = pair.pair_look(cfg, h, code, me, d)
    if st != 200: return pair_doc(cfg, h, pair_form(PAIR_ERRORS.get(s, PAIR_ERRORS["busy"]), code) + ("<p><a href='%s'>Sign in again</a></p>" % _h.escape(back) if s == "fresh_required" else ""))
    if s["approved"]: return pair_doc(cfg, h, pair_form(PAIR_ERRORS["already_approved"]))
    hours = s.get("lasts_hours")
    return pair_doc(cfg, h, (
        "%s<p data-testid=pair-confirm>The browser showing code <strong style='font-family:ui-monospace,monospace'>%s</strong> will be signed in here as <strong>%s</strong>.</p>"
        "<p style='font-size:.9rem;color:#555'>It will open your panel and can do there what you can%s. This page cannot see that browser: "
        "approve only if it is in front of you, showing this code now. If someone sent you this code or asked you to approve it, do not.</p>"
        "<form method=post style='display:inline'><input type=hidden name=step value=approve><input type=hidden name=code value='%s'><button type=submit>Approve</button></form> "
        "<a href='/panel/approve'>Cancel</a>") % (attach.ATTACH_SAY % _h.escape(s["attach"]) if s.get("attach") else "", _h.escape(s["code"]), _h.escape(str(s["account"])),
                                                  ", and stays signed in for %d hour%s at most" % (hours, "" if hours == 1 else "s") if hours else "", _h.escape(s["code"])))


def pair_answer(h, m, p, q):
    """the doors pair.py lists (server/caller.py calls this only while outside sign-in is on; off, their paths are answered as undeclared ones)"""
    cfg = config.CFG
    bad = session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=session.OWN + [("Connection", "close")])
    n = int(h.headers.get("Content-Length") or 0)
    if n > 4096: h.close_connection = True; return h.send(413, {"error": "too large"}, headers=session.OWN + [("Connection", "close")])
    raw = h.rfile.read(n) if n else b""
    want = {"/api/auth/instance": ("GET",), "/api/auth/pair/wait": ("GET",), "/panel/approve": ("GET", "POST")}.get(p, ("POST",))
    if m not in want: return h.send(405, {"error": "%s only" % "/".join(want)}, headers=session.OWN + [("Allow", ", ".join(want))])
    if p == "/api/auth/instance":
        return h.send(200, {"admin_exists": True, "email_link": False, "mail_captured": False, "pair": True, "pair_approve": cfg["origin"] + "/panel/approve"}, headers=session.OWN)
    if p == "/api/auth/pair/wait": return pair.pair_wait(cfg, h)
    return pair._pair_route(cfg, h, m, p, raw)
