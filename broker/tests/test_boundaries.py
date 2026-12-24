"""The broker's folders depend on each other in one direction."""
import ast
from pathlib import Path

ROOT = Path(__file__).parents[1] / "vexa_broker"
#: from the inside out: a folder imports only from those before it
ORDER = ["door", "store", "outside", "connections", "hooks", "calls", "held", "connect", "e2e", "bots", "own_caller"]
#: The Gmail and Google Calendar code. The calls that are not declared in a Connection's record are here, so `calls`
#: and `connect` reach into it and it makes its own calls through `calls`; it goes when both are declared Connections.
BUILT_IN = "google"
MAY_REACH_BUILT_IN = {"calls/request.py", "connect/accounts.py", "connect/grant.py", "connect/own_app.py", "connect/sign_in.py",
                         "own_caller/__init__.py", "own_caller/calendar_events.py", "own_caller/providers.py"}


def reaches():
    """(file, the folder it imports from) for every import across folders"""
    for file in sorted(ROOT.glob("*/*.py")):
        here = file.parent.name
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level == 2:
                for name in [node.module.split(".")[0]] if node.module else [a.name for a in node.names]:
                    if name in (*ORDER, BUILT_IN) and name != here:
                        yield f"{here}/{file.name}", name


def test_every_folder_has_its_place():
    assert {p.parent.name for p in ROOT.glob("*/__init__.py")} == {*ORDER, BUILT_IN}


def test_no_folder_reaches_outward():
    wrong = [(file, to) for file, to in reaches()
             if to != BUILT_IN and not file.startswith(BUILT_IN) and ORDER.index(to) > ORDER.index(file.split("/")[0])]
    assert wrong == []


def test_the_built_in_mail_and_calendar_are_reached_from_the_listed_files_only():
    assert {file for file, to in reaches() if to == BUILT_IN} == MAY_REACH_BUILT_IN
    assert {to for file, to in reaches() if file.startswith(BUILT_IN)} <= {"door", "store", "outside", "connections", "calls"}


def test_the_bots_door_reaches_only_the_door_and_the_store():
    assert {to for file, to in reaches() if file.startswith("bots/")} <= {"door", "store"}
