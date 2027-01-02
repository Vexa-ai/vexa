"""Ending what stands at a service: the Grant, and the key at the Broker.

The Grant ends at once and in the Brain, so from that moment nothing is asked with the key. That the key itself is gone, only the Broker knows. What it does
not confirm is written down (ending.py) and tried again, by whoever asks and by the Worker once a minute.
"""

import time

from core.api.connections.broker import there_is_one
from core.api.connections.broker_right import broker_may_not, broker_may_read
from core.api.connections.described import all_of, connection_of
from core.api.connections.ending import ALL_OF_THEM, a_line, ask_to_end, line_of, put, said_yes, still_ending, take_out, to_the_end
from core.api.connections.grant import connected_names, end_grants
from core.api.request import time_limit

AT_MOST = 25                        # seconds of each minute for these ends: what else time brings needs the rest


def disconnect(caller, connection):
    """* Closes the Grant and ends the key at the Broker. Asked again, it goes on with what is left.

    -> {state}: "ended"; "ending"; "not_confirmed": over, but nobody could say that the key is gone."""
    return {"state": _end(caller, connection_of(caller, connection))}


def all_connected(caller) -> list:
    """* What the caller has at services, a line for each, as ending.py keeps them. Asked before their Account is shut: a shut one sees no Connection."""
    names = connected_names(caller)
    return [a_line(caller.account, found, found.name in names or broker_may_read(caller, found.id)) for found in all_of(caller)
            if (found.owner == caller.account if found.own else found.name in names)]


def close_all(caller, lines=()) -> str:
    """* Everything the caller has at services, before they are erased. lines: as all_connected gave them; they are kept, so at the next try there are none to give.
    -> the state of it all, as above. The erase waits while it is "ending"."""
    for line in lines: put(line)
    mine = [line for line in still_ending() if line["account"] == caller.account]
    states = {"not_confirmed"} if connected_names(caller) - {line["name"] for line in mine} else set()      # its Package was taken away, or the lines were lost
    end_grants(caller)                                      # first: what gives access goes before the Broker is asked
    for line in mine:
        states.add(state := ask_to_end(line))
        if state != "ending": take_out(line)
    # Accounts and addresses for events that no Grant uses are at the Broker too. Last: where an account ends, it may make such an address to tell of it.
    if there_is_one() and not said_yes(caller.account, ALL_OF_THEM): states.add("ending")
    return next((state for state in ("ending", "not_confirmed") if state in states), "ended")


def go_on_ending() -> list:
    """* What is not confirmed yet, for some seconds of each minute. -> of the people who are erased: the names of what is still open."""
    stop = time.monotonic() + AT_MOST
    for line in still_ending():
        if time.monotonic() >= stop: break
        time_limit.begin()                              # each has the whole time for itself, or a silent one would leave none to write that down
        if not line_of(line["account"], line["connection"]): continue       # connected again meanwhile: what is there now is not to end
        if ask_to_end(line) == "ending": to_the_end(line)
        else: take_out(line)
    return sorted({line["name"] for line in still_ending() if line.get("left")})


def _end(caller, found) -> str:
    """What gives access goes first, each time it is asked: a line that waits already may be older than a new Grant."""
    had = broker_may_read(caller, found.id) if found.own else end_grants(caller, found.name)
    if found.own: broker_may_not(caller, found.id)          # so the Broker drops the key by itself too
    line = line_of(caller.account, found.id)
    if had or not line:
        line = a_line(caller.account, found, had)
        put(line)
    state = ask_to_end(line)
    if state != "ending": take_out(line)
    return state
