"""python3 -m pkg <verb>: from package folders to one request, and the answer.

    build   <package>...              make each release and print it; asks nobody
    try     <verb> <package>...       ask the brain what a verb would do; writes nothing, prints the digest of the answer
    install <package>...              put these packages in force, all in one transaction. When records people have would not fit, or
                                      something stands in the way, it looks first, says so, and then writes or refuses
    back    <package>@<version>...    put an earlier release in force again
    end     <package>...              take these packages out of force
    signin                            sign in through the browser, and say who is signed in

    --digest <digest>                 write only what `try` answered; refused if the brain has changed since
    --only <kind of change>,...       write at once if nothing else would happen: new, changed, gone, gains, loses; not with --digest
    --accept-misfits <kind>,...       go on though more than a tenth of this kind's records would not fit,
                                      those that an erase left and nobody may change counted too
    --outside-range <package>,...     go on though these packages in force use a coming one by a range that leaves it out; it is said
    --at <group>                      in force in this group and every group inside it, not for everyone; its id. Only the person who made
                                      the group may
    --brain <address>                 which brain
    --token-file <file>               a signed token instead of the stored sign-in

Whoever signs in acts as an ordinary person, and the brain takes a request for packages only from its operator, or from a member of the
operator's group who has just signed in again. So `try`, `install`, `back` and `end` are given a signed token that names the operator, and with --at one that names
the person who made the group.
"""

import argparse
import concurrent.futures
import json
import signal
import sys
import time
import traceback
import uuid

from pkg import install, read, schema, send

VERBS = ("build", "try", "install", "back", "end", "signin")
KINDS = ("new", "changed", "gone", "gains", "loses")     # misfits are looked at first: how many of a kind is for a person to accept
LOOKED_AT = ("not_only_these", "in_the_way")             # a write in one call that is refused so is looked at, and said in full


def main(args, brain=None):
    """Exit code: 0 done, or nothing had to change; 1 refused, here or by the brain; 2 the command was not understood. A stop by
    Ctrl-C or SIGTERM goes up as KeyboardInterrupt, carrying in `written` what is known of the write."""
    verb, names, options = parse(args)
    if verb == "build":
        for _, parts in install.releases(names):
            send.tell(*parts["release.json"].decode().split("\n"))
        return 0
    if verb == "signin":
        send.tell("signed in to " + send.sign_in(options.brain))
        return 0

    looking = verb == "try"
    if looking:
        verb, names = names[0], names[1:]
    brain = brain or send.HttpBrain(options.brain, options.token_file, at=options.at)
    started, computing, took = time.monotonic(), time.process_time(), {}
    with send.counting() as count, concurrent.futures.ThreadPoolExecutor(1) as pool:
        unedited = None if looking else pool.submit(install.refuse_edited_installer)      # beside the reading; nothing is written before it has answered
        try:
            changes = install.changes_for(verb, names, brain, outside_range=options.outside_range)
        finally:
            if unedited:
                unedited.result()                            # an edited installer is said first, whatever else it found
    if verb == "install":
        send.tell(*schema.of_changes(changes), file=sys.stderr)      # a signal: it refuses nothing
    took["compile"] = time.process_time() - computing
    took["read"] = max(0.0, time.monotonic() - started - took["compile"])       # compile is the time of every thread, so it may pass the clock
    requests, kb, rounds, (slowest, route) = send.asked(count)
    asked = "%d requests, %d KB, %d rounds, slowest %s %.1f" % (requests, kb, rounds, route, slowest)

    logged, written = [], "nothing was written"
    at_once = not (looking or options.only or options.digest or options.accept_misfits)

    def ended(answer, how, code):
        if not logged:                                   # one line for one request, also when a stop comes while it is written
            logged.append(how)
            took["all"] = time.monotonic() - started
            send.log(send.home(), changes, answer, how, took, options.at)
            said = ["%s %.1f" % one + (" (%s)" % asked if one[0] == "read" else "") for one in took.items()]
            send.tell("seconds: " + ", ".join(said), file=sys.stderr)   # of a stopped one too: which part was slow
        return code

    def timed(name, ask, *given):
        begun = time.monotonic()
        try:
            return ask(brain, changes, *given)
        finally:
            took[name] = time.monotonic() - begun

    try:
        if options.only and not looking:
            send.say_before(changes)
            written = send.UNKNOWN
            answer = timed("write", send.write_only, options.only)
            written = "it was written"
            ended(answer, "written", 0)
            send.say(answer, changes, names_after(brain, answer, changes))
            return 0
        if at_once:
            written = send.UNKNOWN
            try:
                answer = timed("write", send.write_only, KINDS)
            except send.Refused as refused:
                if refused.reason not in LOOKED_AT:
                    raise
                written = "nothing was written"
            else:
                written = "it was written"
                ended(answer, "written" if answer.late or send.does_something(answer) else "looked", 0)
                send.say(answer, changes, names_after(brain, answer, changes))
                return 0
        answer = timed("look", send.look)
        send.say(answer, changes, send.names_in(brain, answer, changes))
        many = send.too_many_misfits(answer, options.accept_misfits)
        if many:
            send.tell("too many records would not fit; to go on: --accept-misfits " + ",".join(many))
        if answer.in_the_way or many:
            return ended(answer, "in the way", 1)
        if looking:
            send.tell("digest " + answer.digest)
        if looking or not send.does_something(answer):
            return ended(answer, "looked", 0)
        written = send.UNKNOWN
        timed("write", send.write, options.digest or answer.digest)
        written = "it was written"
        return ended(answer, "written", 0)
    except send.Refused as refused:
        ended(None, refused.reason, 1)
        raise
    except send.NoAnswer:
        ended(None, "no answer", 1)
        raise
    except KeyboardInterrupt as stop:
        ended(None, "interrupted", 1)
        stop.written = written
        raise


def names_after(brain, answer, changes):
    """The same names for what is written already: that they cannot be read is no reason to say the install failed"""
    try:
        return send.names_in(brain, answer, changes)
    except (Exception, SystemExit) as error:             # whatever it is, the write is done, and that is said first
        send.tell("written; who and what is meant below could not be read: %s" % error)
        return {}


def parse(args):
    """(verb, names, options). A verb or an option that is not above ends here, with the text above."""
    reader = argparse.ArgumentParser(prog="python3 -m pkg", usage=__doc__, add_help=False)
    reader.add_argument("verb", choices=VERBS)
    reader.add_argument("names", nargs="*")
    reader.add_argument("--digest")
    reader.add_argument("--only", type=words, default=[])
    reader.add_argument("--accept-misfits", type=words, default=[])
    reader.add_argument("--outside-range", type=words, default=[])
    reader.add_argument("--at", type=an_id)
    reader.add_argument("--brain")
    reader.add_argument("--token-file")
    options = reader.parse_intermixed_args(args)
    if set(options.only) - set(KINDS):
        reader.error("--only takes " + ", ".join(KINDS))
    if options.only and (options.digest or options.accept_misfits):
        reader.error("--only writes without a look, so it takes no --digest and no --accept-misfits")
    if options.verb == "try" and (options.only or options.digest):
        reader.error("try writes nothing, so it takes no --only and no --digest")
    if options.at and options.verb in ("build", "signin"):
        reader.error("%s is for no group, so it takes no --at" % options.verb)
    needed = {"signin": 0, "try": 2}.get(options.verb, 1)
    if len(options.names) < needed or options.verb == "try" and options.names[0] not in ("install", "back", "end"):
        reader.error("name a package")
    return options.verb, options.names, options


def words(text):
    return [word for word in text.split(",") if word]


def an_id(text):
    return str(uuid.UUID(text))


def run(args):
    try:
        return main(args)
    except read.Refused as refused:
        send.tell(refused, file=sys.stderr)
    except send.Refused as refused:
        send.tell(*send.refusal(refused), file=sys.stderr)
    except send.NoAnswer as error:
        send.tell("the brain gave no answer: %s" % error, file=sys.stderr)
    except SystemExit as end:
        if not isinstance(end.code, str):
            raise
        send.tell(end.code, file=sys.stderr)
    except KeyboardInterrupt as stop:                    # Ctrl-C, or SIGTERM through on_term: the shell's codes for them
        send.tell("stopped: " + getattr(stop, "written", "nothing was written"), file=sys.stderr)
        return 143 if stop.args == ("SIGTERM",) else 130
    except OSError as error:                             # a file, or a sign-in with nobody there
        send.tell("cannot go on: %s" % error, file=sys.stderr)
    except Exception as fault:                           # its text may hold what a server sent, so it is shown as all else is
        at = traceback.extract_tb(fault.__traceback__)[-1]
        send.tell("the installer stopped at a fault of its own, %s: %s (%s, line %d)" % (type(fault).__name__, fault, at.filename, at.lineno),
                  file=sys.stderr)
    return 1


def on_term(signum, frame):
    """SIGTERM stops the command as Ctrl-C does, so the request is logged and a write that may have been done is said"""
    raise KeyboardInterrupt("SIGTERM")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, on_term)
    sys.exit(run(sys.argv[1:]))
