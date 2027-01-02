"""Commands on the machine itself, for whoever has the machine:   python -m core.api.server.command <command>

    key --for <address or id of an Account> --what machine|broker --days <1 to 15> --into <file>     a key, into a file only its owner can read
    key --what agent --days <1 to 15> --into <file>                 one for an agent beside the core, which takes the jobs of everybody: it is nobody's
    key --take-back <id> --for <address or id of its Account>       from now on it opens nothing. One of an agent: --what agent in place of --for
    link <address> [--confirm]  a link to sign in with, once; --confirm: on the host of the confirm page, which has logins of its own
    check                       does what was made from the truth still agree with it
    again                       makes it again. The API must be down

Exit 0: done. 1: refused, with one line why. 2: called in a wrong way.
"""

import argparse
import datetime
import os
import sys
import uuid

from core.api.keys import our_keys, sign
from core.api.keys.token import DAY, make_token, take_back
from core.api.request import outside
from core.api.request.forms import SIGNING_IN, WORKER
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.server import start, wire
from core.api.signin.link import make_link
from shared import postgres


def main(arguments) -> int:
    asked = _read(arguments)
    try: return int(asked.do(asked) or 0)
    except (Refusal, OSError, postgres.Error) as no: print("refused: %s" % _why(no), file=sys.stderr)
    return 1


def _read(arguments):
    reader = argparse.ArgumentParser(prog="command", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = reader.add_subparsers(required=True, metavar="command")
    for name, do in (("key", key), ("link", link), ("check", check), ("again", again)): commands.add_parser(name).set_defaults(do=do)
    one = commands.choices["key"]
    one.add_argument("--for", dest="account")
    one.add_argument("--what", choices=("machine", "broker", "agent"))
    one.add_argument("--days", type=int, choices=range(1, 16), metavar="1..15")
    one.add_argument("--into")
    one.add_argument("--take-back", type=uuid.UUID)
    commands.choices["link"].add_argument("address")
    commands.choices["link"].add_argument("--confirm", action="store_true")
    asked = reader.parse_args(arguments)
    if asked.do is key:
        new, whose = [asked.days, asked.into], bool(asked.account) != (asked.what == "agent")         # of an agent, or of an Account
        if not whose or not (not any([*new, asked.account and asked.what]) if asked.take_back else all([*new, asked.what])):
            reader.error("key: --what, --days and --into, with --for but for an agent; or --take-back with --for, or with --what agent")
    return asked


def _why(no):
    """A text of the database names what stands in it, so only its sort is said."""
    if isinstance(no, Refusal): return no.say or no.why
    return "%s %s" % (type(no).__name__, no.sqlstate or "") if isinstance(no, postgres.Error) else no.strerror


# ---- as the API's own user

def key(asked):
    """* The key goes into the file and is said nowhere; its id, by which it can be taken back, is all that is printed."""
    _, keys = _begin("BRAIN_DSN", machine_signing=_must("BRAIN_MACHINE_KEY"))
    now = int(outside.outside().clock())
    account = _account(asked.account) if asked.account else None
    if asked.take_back: return take_back(str(asked.take_back), now + 15 * DAY, account or WORKER)
    file = os.open(asked.into, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)        # one that is there already is never written over
    try:
        made = make_token(account, {"kind": asked.what}, now + asked.days * DAY)
        with os.fdopen(file, "w") as into: into.write(made)
    except BaseException:
        os.unlink(asked.into)
        raise
    print(sign.check_signed(made, keys.machine_signing.public().of("key"))["id"])


def _account(said):
    """An id as it is. An address: whoever proved it last when they signed in."""
    try: return str(uuid.UUID(said))
    except ValueError: pass         # no id, so it is an address
    with as_caller(SIGNING_IN) as base: [(account,)] = base.execute("SELECT core_account_at(%s)", (said.strip().lower(),))
    if account is None: raise Refusal(404, "not_found", "Nobody here has this address.")
    return account


def link(asked):
    """* The link alone on stdout, so that it can be handed on."""
    settings, keys = _begin("BRAIN_DSN", "BRAIN_ENCRYPTING_KEY", "PANEL_ORIGIN", "CONFIRM_ORIGIN", "BRAIN_SIGNIN", "BRAIN_MADE_UP_PEOPLE", "BRAIN_IDS_FROM")
    host = start.hosts_from(settings, keys).get("confirm" if asked.confirm else "main")
    if host is None: raise Refusal(404, "not_found", "This Brain has no confirm page: CONFIRM_ORIGIN is not set.")
    made = make_link(host, asked.address)
    print(made["link"])
    print("once, until %s" % datetime.datetime.fromtimestamp(made["until"], datetime.UTC).strftime("%H:%M UTC"), file=sys.stderr)


def _begin(*names, machine_signing=None):
    """What is outside, for one command: two connections, and of the keys only the one it needs."""
    settings = {**start.settings_from(os.environ, only=names), "pool_max": 2}
    keys = our_keys.keys_from(encrypting=settings["encrypting_key"], machine_signing=machine_signing)
    outside.use(wire.real(settings, keys))
    return settings, keys


# ---- as the owner of the database

def check(asked):
    """* 1 when something differs."""
    with _owner() as base: rows = base.execute("SELECT name, differs FROM core_check_made()").fetchall()
    for name, differs in rows: print("%-8s %d" % (name, differs))
    return any(differs for _, differs in rows)


def again(asked):
    """* The database refuses it while anybody else is connected."""
    with _owner() as base: rows = base.execute("SELECT name, changed, seconds FROM core_make_again()").fetchall()
    for name, changed, seconds in rows: print("%-8s %d changed, %d s" % (name, changed, seconds))


def _owner(): return postgres.connect(_must("MIGRATE_DSN"), connect_timeout=10)


def _must(name):
    if not os.environ.get(name): raise SystemExit("refused: %s is missing" % name)
    return os.environ[name]


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
