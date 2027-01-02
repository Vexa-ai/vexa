"""Starts the process, and stops it in order.

    settings ──> keys ──> what stands outside ──> the listener, the Worker ──> the ports

Nothing else in the code reads the environment, but command.py beside it. What is missing or wrong stops the start, with one line that names the setting and never its value.
"""

import os
import re
import signal
import threading
import time
import uuid
from typing import Any, Callable, NamedTuple
from urllib.parse import urlsplit

from core.api.changes import leader
from core.api.changes.listener import follow
from core.api.keys import our_keys
from core.api.nodes.settings import heard
from core.api.request import fault, outside, time_limit
from core.api.runs import worker
from core.api.server import caller, connection, places, wire
from core.api.server.published import HOST
from core.api.signin import provider
from core.api.signin.host import ON_THIS_COMPUTER, Host

PORTS = {"main": 8080, "pages": 8081, "confirm": 8082}
SECONDS_TO_STOP = time_limit.REQUEST_SECONDS     # the machine waits a little longer before it ends the process


# ---- the process

def main() -> None:
    """* Runs until it is told to stop."""
    given = [name for name in NOT_HERE if os.environ.get(name)]
    if given: raise SystemExit("%s must not be given to the API" % ", ".join(given))
    settings = settings_from(os.environ)
    _refuse_what_does_not_go_together(settings)
    keys = keys_from(settings)
    outside.use(wire.real(settings, keys))
    caller.HOSTS.update(hosts_from(settings, keys))

    # What fails in a thread of its own takes nobody down with it, and the log says so without the text of the error, as of any other fault
    threading.excepthook = lambda fell: fault.say_fault(fell.thread.name if fell.thread else "thread", fell.exc_value, None)
    signal.signal(signal.SIGTERM, _told_to_stop)
    signal.signal(signal.SIGINT, _told_to_stop)

    leader.lead()                               # the listener begins with it
    follow(heard)                               # what a Keeper sets counts here at once, whichever process they set it by
    worker.start()
    listeners = [connection.Listener((settings["listen_on"], port), site) for site, port in PORTS.items() if site != "confirm" or settings["confirm_origin"]]
    for listener in listeners: threading.Thread(target=listener.serve_forever, daemon=True, name=listener.site).start()

    while not time_limit.STOPPING: time.sleep(0.2)
    _end()


def _told_to_stop(*_): time_limit.leave()       # a signal may take no lock, and to set an Event takes one


def _end():
    """Requests are taken as long as this lasts. As soon as nothing is at work the process is over, and with
    it all its threads. That nobody is sent here any more, the machine sees to before it tells us to stop."""
    until = time.monotonic() + SECONDS_TO_STOP
    worker.stop(5)
    while time.monotonic() < until and not places.all_answered(): time.sleep(0.1)
    os._exit(0)                                 # a thread that hangs must not keep the process


# ---- the forms of a setting: a text becomes a value, or a ValueError says what it should be

def _text(text): return text


def _whole(least, most):
    def read(text):
        if not re.fullmatch(r"[0-9]{1,9}", text) or not least <= int(text) <= most: raise ValueError("a number from %d to %d" % (least, most))
        return int(text)
    return read


def _origin(text):
    """https and a host, nothing behind it. http only on this very computer: the cookie of a login must not go open over a network."""
    parts = urlsplit(text.rstrip("/"))
    here = parts.hostname in ON_THIS_COMPUTER
    if parts.scheme not in (("https", "http") if here else ("https",)) or not parts.hostname or parts.path or parts.query or parts.fragment or "@" in parts.netloc:
        raise ValueError("https:// and a host, with nothing behind it")
    return "%s://%s" % (parts.scheme, parts.netloc.lower())


def _inside(text):
    parts = urlsplit(text.rstrip("/"))
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path or parts.query or parts.fragment or "@" in parts.netloc:
        raise ValueError("http:// or https://, and a host, with nothing behind it")
    return text.rstrip("/")


def _host(text):
    if len(text) > 200 or not HOST.fullmatch(text): raise ValueError("the name of a host, in small letters")
    return text


def _yes(text):
    if text != "yes": raise ValueError("yes, or nothing")
    return True


def _interface(text):
    if not re.fullmatch(r"([0-9]{1,3}\.){3}[0-9]{1,3}", text): raise ValueError("an address of this machine in numbers, 0.0.0.0 for all of them")
    return text


def _id(text): return str(uuid.UUID(text))


def _keys_of_people(folder):
    """`<id of the Account>.pub`: the public key of somebody who signs what they do."""
    files = [name for name in os.listdir(folder) if name.endswith(".pub")]
    return {_id(name[:-len(".pub")]): our_keys.keys_from(machine=os.path.join(folder, name)).machine for name in files}


# ---- the settings

class Setting(NamedTuple):
    name: str                                   # as it stands in the environment
    key: str                                    # as it stands in outside().settings
    form: Callable[[str], Any] = _text
    usual: Any = None
    must: bool = False


SETTINGS = (
    Setting("BRAIN_DSN", "dsn", must=True),
    Setting("BRAIN_LISTEN_DSN", "listen_dsn"),                      # straight to the database, where the other goes by a pooler
    Setting("BRAIN_POOL_MAX", "pool_max", _whole(2, 500), 16),
    Setting("BRAIN_POOL_FOR_COUNTS", "pool_for_counts", _whole(1, 100), 25),    # of 100: the part of these that large counts may have at one time
    Setting("BRAIN_LISTEN_ON", "listen_on", _interface, must=True),     # none is usual: on 127.0.0.1 all looks well from inside, and edge reaches nobody
    Setting("BRAIN_BUILD", "build", usual="unknown"),

    Setting("BRAIN_ENCRYPTING_KEY", "encrypting_key", must=True),   # files, all of them
    Setting("BRAIN_ENCRYPTING_KEY_BEFORE", "encrypting_key_before"),
    Setting("BRAIN_SIGNING_KEY", "signing_key", must=True),
    Setting("BRAIN_MACHINE_PUBKEY", "machine_pubkey", must=True),
    Setting("BRAIN_PERSON_KEYS", "own_keys", _keys_of_people, {}),

    Setting("PANEL_ORIGIN", "panel_origin", _origin, must=True),
    Setting("CONFIRM_ORIGIN", "confirm_origin", _origin),
    Setting("BRAIN_PAGES_HOST", "pages_host", _host),
    Setting("BRAIN_SIGNIN", "signin_services", provider.services_from, ()),
    Setting("BRAIN_MADE_UP_PEOPLE", "made_up_people", _yes, False),      # for a trial alone: addresses of `.test` come in by a link beside a service
    Setting("BRAIN_IDS_FROM", "ids_from", _id),

    Setting("BRAIN_BROKER", "broker_address", _inside),
    Setting("BRAIN_BROKER_HUMAN_KEY_FILE", "broker_person_key"),
)

NOT_HERE = ("MIGRATE_DSN", "BRAIN_MACHINE_KEY")     # with these the process that answers people could do all that the machine may


def settings_from(environment, only=None) -> dict:
    """{key: value} for all of SETTINGS. `only`: the names a command needs; the others have their usual value."""
    return {one.key: _value(one, environment) if only is None or one.name in only else one.usual for one in SETTINGS}


def _value(setting, environment):
    text = environment.get(setting.name, "").strip()
    if not text:
        if setting.must: raise SystemExit("%s is missing" % setting.name)
        return setting.usual
    why = None
    try: return setting.form(text)
    except ValueError as wrong: why = str(wrong)
    except OSError: why = "it cannot be read"
    raise SystemExit("%s: %s" % (setting.name, why))


def keys_from(settings) -> our_keys.Keys:
    """A file that is no key stops the start with the name of its setting."""
    try: return our_keys.keys_from(settings["encrypting_key"], settings["encrypting_key_before"], settings["signing_key"], settings["machine_pubkey"],
                               broker_person=settings["broker_person_key"])
    except SystemExit as no: why = str(no)              # it ends with the path
    wrong = [one.name for one in SETTINGS if isinstance(settings[one.key], str) and why.endswith(": " + settings[one.key])]
    raise SystemExit("%s: this file is not there or is not a key" % ", ".join(wrong) if wrong else why)


def hosts_from(settings, keys) -> dict[str, Host]:
    """The hosts people sign in at, by the name of their port."""
    return {name: Host(name, settings[origin], keys.encrypting) for name, origin in (("main", "panel_origin"), ("confirm", "confirm_origin")) if settings[origin]}


def _refuse_what_does_not_go_together(settings):
    panel, confirm, pages = urlsplit(settings["panel_origin"]), urlsplit(settings["confirm_origin"] or ""), settings["pages_host"]
    if confirm.hostname and (confirm.hostname == panel.hostname or confirm.scheme != panel.scheme):
        raise SystemExit("CONFIRM_ORIGIN: another host than PANEL_ORIGIN, and https like that one")
    for name, other in (("PANEL_ORIGIN", panel.hostname), ("CONFIRM_ORIGIN", confirm.hostname)):
        # Where anybody can have a name, as under co.uk, two strangers end alike too. Which endings those are changes, so they are refused as well.
        if pages and other and pages.split(".")[-2:] == other.split(".")[-2:]:
            raise SystemExit("BRAIN_PAGES_HOST: its last two parts must be others than those of %s, or a page of a person could reach the logins" % name)
    if bool(settings["broker_address"]) != bool(settings["broker_person_key"]):
        raise SystemExit("BRAIN_BROKER and BRAIN_BROKER_HUMAN_KEY_FILE: both, or none")


if __name__ == "__main__": main()
