"""The database that the tests of this folder ask: it keeps the answer of each write, and finds nothing but what a test says is there."""

from core.api.request import outside
from core.api.request.forms import Caller
from shared.stand.database import StandInDatabase

ANNA = Caller("00000000-0000-0000-0000-0000000000a1", "browser")
SETTINGS = {"body_bytes": 1000000, "file_bytes": 1000000, "answer_bytes": 1000000, "read_nodes_most": 50,
            "page_most": 200, "links_look_most": 1000, "yes_days": 7, "install_seconds": 30}
FINDS_NOTHING = ("core_access", "core_brought", "core_kind_for", "core_kind_named", "core_link_names", "core_packages_at", "core_read_nodes")
SAYS_NOTHING = ("core_end_node", "core_lock_first", "core_own_collection", "core_right_ended", "core_set_setting", "core_spend")


class Database(StandInDatabase):
    """told: {function: rows, or what gives them}. kept: {number of a request: its answer}."""

    def __init__(self, **told): super().__init__(**{**dict.fromkeys(FINDS_NOTHING, []), **dict.fromkeys(SAYS_NOTHING, [None]), **told})

    def core_settings_seen(self, at, only_key=None): return [*SETTINGS.items()]

    def core_answer_of(self, request): return [self.kept.get(request)]

    def core_save_answer(self, request, ops, answer):
        assert isinstance(answer, list), "the database keeps only a list of answers"
        self.kept[request] = {"ops": ops, "answer": answer}
        return [None]

    def times(self, function): return len(self.was_asked(function))


def use(**told):
    """This one is the database from now on."""
    database = Database(**told)
    settings = {"confirm_origin": "https://yes.example.test"}
    outside.use(outside.Outside(database=database, clock=lambda: 1893456000.0, settings=settings))       # it is the first day of 2030
    return database
