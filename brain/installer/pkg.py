"""The command of a person.

    python3 -m installer.pkg <verb> ..

    build    <folder>...              works it out and shows it. Asks nobody
    install  <folder>...              puts these Packages in, all together
    back     <Name>@<version>         the earlier version, under the next number
    remove   <Name>...                takes them out. What people wrote with them stays, until somebody decides otherwise
    sign_in                           in the browser. The key only looks and lives an hour

install, back and remove only look, and say what they would change, unless --seen, --only or --ask stands there.

    --brain <address>                 which Brain; or VEXA_BRAIN
    --token-file <file>               a key of a machine, in place of the sign-in
    --inside                          this runs beside the API, in its own network, so the address may be http, as shared/deploy/run/first-packages does
    --at <id>                         the Group where they hold, and in every Group below. Without it: for everyone
    --used <folder>                   build: the folder of one it stands on. As often as needed
    --seen <number>                   writes what a look showed under this number, and refuses when it is another difference by now
    --only new,changed,..             install: writes at once if nothing else would happen: new, changed, gone, back, gains, loses, misfits
    --ask                             shows it, and waits until you have said yes to exactly that on a page of the Brain
    --decide <Package>:<Kind>=stay:<nodes>        what becomes of the Nodes of a Kind that nobody has any more. Also move:<nodes>;
                                      go:15:30, when 15 of them shall end and be kept for 30 days

Exit 0: done, or nothing had to change. 1: refused, or it waits for a person. 2: the command was not understood."""
import argparse
import json
import os
import signal
import sys
import uuid

from installer import Refused
from installer.install import backs, installs, removes
from installer.send import sign_in as signing_in
from installer.send.brain import send, wait_for_yes
from installer.send.bundle import bundle, writes
from installer.send.http import Brain
from installer.send.say import plain, say


def build(folders, used=()):
    """the request as it would look. Asks nobody"""
    return bundle(installs(folders, None, None, used=used))


def packages_for(verb, what, brain, key, group):
    """the Packages of the request"""
    if verb == "install": return installs(what, brain, key, group)
    if verb == "remove": return removes(what)
    if len(what) != 1 or "@" not in what[0]: raise Refused("miswritten", "say <Name>@<version>, one at a time")
    name, _, version = what[0].partition("@")
    return backs(name, version, brain, key, group)


# ---- The command as it was typed

def main(args):
    said = understood(args)
    if said.verb == "build": return show([json.dumps(build(said.what, said.used), indent=1, ensure_ascii=False)])
    if not said.brain: raise Refused("missing", "say which Brain: --brain and its address, or VEXA_BRAIN")
    if said.verb == "sign_in": return show(["signed in to " + signing_in.sign_in(said.brain)])
    brain = Brain(said.brain, said.inside)
    key = signing_in.key_in(said.token_file) if said.token_file else lambda: signing_in.kept_key(said.brain)
    return ask(bundle(packages_for(said.verb, said.what, brain, key, said.at), said.at, said.seen, said.only, by_kind(said.decide)), brain, key, said.ask)


def ask(asked, brain, key, asks_here=False):
    """One request and its answer in words"""
    try:
        answer = send(asked, brain, key)
        show(say(answer))
        if asks_here and (answer.changes or answer.says) and not answer.in_the_way:
            asked = with_a_yes(asked, answer.seen)
            answer = send(asked, brain, key)
            show(say(answer) if answer.confirm else ["it is in"])
        if answer.confirm:
            answer = wait_for_yes(asked, answer, brain, key)
            show(["it still waits for your yes there"] if answer.confirm else say(answer))
        if not writes(asked) and (answer.changes or answer.says) and not answer.in_the_way: show(["to put in exactly this: the same install, back or remove with --seen " + answer.seen])
        return 1 if answer.confirm or answer.in_the_way else 0
    except KeyboardInterrupt as stop:
        stop.known = "nobody knows whether it was written: look again" if writes(asked) else "nothing was written"
        raise


def with_a_yes(asked, seen):
    """the same Packages and decisions as in the look, to be written if the difference is still the one that was shown"""
    return bundle(asked["packages"], asked["group"], seen, decided=asked.get("decided"))


def show(lines, where=None):
    """0, so that a verb that only shows can end with it"""
    for line in lines: print("\n".join(map(plain, line.split("\n"))), file=where)
    return 0


def understood(args):
    reader = argparse.ArgumentParser(prog="python3 -m installer.pkg", usage=__doc__, add_help=False)
    reader.add_argument("verb", choices=("build", "install", "back", "remove", "sign_in"))
    reader.add_argument("what", nargs="*")
    reader.add_argument("--brain", default=os.environ.get("VEXA_BRAIN"))
    reader.add_argument("--token-file")
    reader.add_argument("--inside", action="store_true")
    reader.add_argument("--at", type=lambda text: text if text == "all" else str(uuid.UUID(text)), default="all")
    reader.add_argument("--used", action="append", default=[])
    reader.add_argument("--seen")
    reader.add_argument("--only", type=lambda text: text.split(","), default=[])
    reader.add_argument("--ask", action="store_true")
    reader.add_argument("--decide", type=decision, action="append", default=[])
    said = reader.parse_intermixed_args(args)
    if said.only and said.verb != "install": reader.error("only an install may go in without a look")
    if said.ask and (said.seen or said.only): reader.error("--ask looks first: it stands without --seen and --only")
    if not said.what and said.verb != "sign_in": reader.error("say of which Package")
    if said.inside and not said.token_file: reader.error("a person signs in from outside: --inside goes with --token-file")
    return said


def decision(text):
    """Library:Note=go:15:30 as (Package, Kind, what becomes of its Nodes)"""
    whose, _, what = text.partition("=")
    package, _, kind = whose.partition(":")
    if not (package and kind): raise ValueError(text)
    does, *numbers = what.split(":")
    if len(numbers) != {"stay": 1, "move": 1, "go": 2}.get(does): raise ValueError(text)
    return package, kind, {"do": does, **dict(zip(("nodes", "days"), map(int, numbers)))}


def by_kind(said):
    out = {}
    for package, kind, what in said: out.setdefault(package, {})[kind] = what
    return out


def stop(number, frame): raise KeyboardInterrupt("SIGTERM")      # a stop from outside also says what is known of the write


def run(args):
    try: return main(args)
    except Refused as no: show(say(no), sys.stderr)
    except KeyboardInterrupt as stopped:
        show(["stopped: " + getattr(stopped, "known", "nothing was written")], sys.stderr)
        return 143 if stopped.args else 130                 # as the shell says it of SIGTERM and of Ctrl-C
    except OSError as wrong: show(["cannot go on: %s" % wrong], sys.stderr)
    return 1


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    sys.exit(run(sys.argv[1:]))
