"""The people of the stand, their Groups, their programs, and who has which Right. All of it is made up."""

NUMBERS = {     # up to 50 those of the examples in shared/contracts, which say the same people and Nodes by their ids
    "Anna": 1, "Meeting": 2, "Notes job": 3, "Page job": 5, "A model": 6, "Plan": 7, "Acme": 20, "Handbook": 21,
    "Dana": 101, "Carl": 102, "Boris": 103, "Fay": 104, "Eve": 105, "Acme Sales": 106, "Anna's program": 107, "Carl's program": 108,
    "Page": 111, "Long page": 112}
ALL = "00000000-0000-0000-0000-000000000001"        # the Group of everybody, as in core/sql/nodes/caller.sql#core_all_group

WORKER = "00000000-0000-0000-0000-000000000002"     # the Account of the Brain itself, as in core/sql/nodes/caller.sql#core_worker_account

_PERSON, _GROUP, _PROGRAM = "person", "group", "program"
_ACCOUNTS = {"Dana": _PERSON, "Anna": _PERSON, "Carl": _PERSON, "Boris": _PERSON, "Fay": _PERSON, "Eve": _PERSON, "Acme": _GROUP, "Acme Sales": _GROUP,
             "Anna's program": _PROGRAM, "Carl's program": _PROGRAM}
ONLY_LOOKS = {"Anna's program"}                     # its person lets it see and change nothing, so it takes no job


def id_of(name: str) -> str:
    """The id of somebody or something of the stand, the same in every run and in every file here."""
    number = NUMBERS[name]
    return "%08d-0000-4000-8000-%012d" % (number, number)


def accounts() -> dict[str, dict]:
    brain = {"the Worker": {"id": WORKER, "name": "the Worker", "kind": "worker", "email": None}}
    return brain | {name: {"id": id_of(name), "name": name, "kind": kind, "email": "%s@example.test" % name.lower() if kind == _PERSON else None}
            for name, kind in _ACCOUNTS.items()}


def stands() -> dict[str, str]:
    """In which Group a Group or a Node stands, by their ids. Both Groups are closed, so no Right comes into one from outside. What is not here stands in the Group its owner has for
    themselves."""
    return {id_of(what): _id(where) for what, where in {"Acme": ALL, "Acme Sales": "Acme", "Handbook": "Acme", "Page": ALL}.items()}


def rights() -> list[dict]:
    """Who has which Right in which Group. Whoever is in Acme Sales sees what is in Acme too."""
    given = [("Dana", "keep", ALL), ("Anna", "keep", "Acme"), ("Carl", "keep", "Acme"), ("Acme Sales", "see", "Acme"), ("Boris", "keep", "Acme Sales"), ("Fay", "change", "Acme Sales")]
    return [{"who": _id(who), "right": right, "group": _id(group)} for who, right, group in given]


def _id(name): return name if name == ALL else id_of(name)
