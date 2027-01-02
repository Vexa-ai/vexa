"""The key the installer asks with: how a person gets one, and where it is kept on this machine.

The person says yes in the browser, and the key only looks. It lives an hour and is not renewed: what is to be written waits for another yes, on the Brain's own page.
This is the Brain's OAuth, as a program on this machine uses it."""
import base64
import hashlib
import json
import os
import re
import secrets
import stat
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from installer import Refused
from installer.send.http import A_FORM, Brain, origin_of, same_origin

WHERE_TO_ASK = "/.well-known/oauth-authorization-server/api/oauth"
AT_MOST = 300                                               # seconds a person has for it
BEFORE_ITS_END = 60                                         # seconds: a key this near its end is not used any more
ONE_WORD = re.compile(r"[!-~]+")


def sign_in(address, open_page=webbrowser.open, wait=AT_MOST):
    """Gives the address the key is kept for. `open_page` shows an address to the person"""
    brain = Brain(address)
    said = asked(brain, "GET", WHERE_TO_ASK, 200)
    ask_at, register_at, key_at = (own(brain, said.get(name)) for name in ("authorization_endpoint", "registration_endpoint", "token_endpoint"))
    came = {}
    catcher = HTTPServer(("127.0.0.1", 0), catching(came))
    try:
        back = "http://127.0.0.1:%d/callback" % catcher.server_port
        client = text_in(asked(brain, "POST", register_at, 201, {"redirect_uris": [back], "client_name": "installer", "token_endpoint_auth_method": "none",
                                                                  "grant_types": ["authorization_code"]}), "client_id")
        proof, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
        page = brain.address + ask_at + "?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": client, "redirect_uri": back, "state": state, "resource": brain.address + "/mcp", "scope": "look",
            "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode(), "code_challenge_method": "S256"})
        listen(catcher, came, wait, lambda: open_page(page))
    finally: catcher.server_close()
    if came.get("state") != state: raise Refused("not_sent", "what came back is not the answer to this question")
    if "code" not in came: raise Refused("said_no", came.get("error_description") or came.get("error") or "no yes came back")
    key = asked(brain, "POST", key_at, 200, {"grant_type": "authorization_code", "code": came["code"], "client_id": client, "redirect_uri": back,
                                              "code_verifier": proof, "resource": brain.address + "/mcp"}, {"Content-Type": A_FORM})
    lives = key.get("expires_in")
    keep(brain.address, one_word(text_in(key, "access_token")), time.time() + (lives if isinstance(lives, (int, float)) else 0))
    return brain.address


def asked(brain, method, path, status, body=None, headers=None):
    reply = brain.ask(method, path, body, headers=headers)
    if reply.status == status: return reply.body
    raise Refused("not_sent", "the sign-in stopped: %s" % (reply.body.get("error_description") or reply.body.get("error") or "the Brain answered %d" % reply.status))


def own(brain, address):
    """the path of an address, when it is of this very Brain: a code and a key go nowhere else"""
    if not isinstance(address, str) or not same_origin(address, brain.address): raise Refused("not_sent", "the Brain names another place to sign in at")
    return urllib.parse.urlsplit(address).path


def text_in(said, name):
    if not isinstance(said.get(name), str): raise Refused("not_sent", "the sign-in stopped: the Brain's answer has no %s" % name)
    return said[name]


# ---- The way back from the browser, to this machine

def listen(catcher, came, wait, begin):
    """Until the answer is here. A browser asks for other things too, such as an icon: those are passed over"""
    until = time.monotonic() + wait
    catcher.timeout = 1
    threading.Thread(target=begin, daemon=True).start()     # a browser that opens slowly must not keep the answer waiting
    while not came and time.monotonic() < until: catcher.handle_request()
    if not came: raise Refused("not_sent", "nobody signed in within %d seconds" % wait)


def catching(came):
    class Page(BaseHTTPRequestHandler):
        timeout = 5                                         # who connects and says nothing is let go

        def do_GET(self):
            parts = urllib.parse.urlsplit(self.path)
            here = parts.path == "/callback"
            if here: came.update({name: values[0] for name, values in urllib.parse.parse_qs(parts.query).items()})
            self.send_response(200 if here else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<!doctype html><title>Signed in</title><p>You can close this page." if here else b"")

        def log_message(self, *said): pass                  # it would print the code
    return Page


# ---- What is kept on this machine

def home():
    """the folder of the keys. VEXA_PKG_HOME names another, for a second Account on this machine"""
    return os.environ.get("VEXA_PKG_HOME") or os.path.join(os.path.expanduser("~"), ".config", "pkg")


def file_of(address): return os.path.join(home(), urllib.parse.urlsplit(address).netloc.replace(":", "_") + ".json")


def keep(address, key, until):
    """whole or not at all, and read by nobody else on this machine"""
    os.makedirs(home(), mode=0o700, exist_ok=True)
    beside = "%s.%d" % (file_of(address), os.getpid())
    try:
        with os.fdopen(os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file: json.dump({"address": address, "key": key, "until": until}, file)
        os.replace(beside, file_of(address))
    finally:
        if os.path.exists(beside): os.remove(beside)


def kept_key(address):
    """The key of the last sign-in, as long as it lives"""
    address = origin_of(address)
    try:
        with open(file_of(address)) as file: kept = json.load(file)
    except (OSError, ValueError): kept = {}
    if kept.get("address") != address or kept.get("until", 0) < time.time() + BEFORE_ITS_END:
        raise Refused("not_sent", "sign in first: python3 -m installer.pkg sign_in --brain %s" % address)
    return one_word(kept["key"])


def key_in(path): return one_word(of_ones_own(path).strip())


def of_ones_own(path):
    """What a file with keys says. One that others may read is not used: it is no secret any more"""
    with open(path, encoding="utf-8") as file:
        mode = os.fstat(file.fileno()).st_mode
        if stat.S_ISREG(mode) and mode & 0o077: raise Refused("not_sent", "others on this machine may read the key in %s. Make a new one, in a file only you can read (chmod 600)" % path)
        return file.read()


def one_word(key):
    """what fits into a header. One that does not is never shown"""
    if not ONE_WORD.fullmatch(key): raise Refused("not_sent", "the key is not one word of plain letters")
    return key
