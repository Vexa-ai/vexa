"""How the tests of this folder act: as anybody comes to the database, by core_act_as, first of all in a write. The owner of the tables calls the doors, for not all of them are
open to the API; whether they may, the guards ask all the same."""
import contextlib

from shared.stand.people import WORKER


@contextlib.contextmanager
def as_account(connection, account, through="browser", only_look=False):
    """one write of this Account, signed in just now: at the end all of it is kept, or nothing"""
    with connection.transaction():
        connection.execute("SET LOCAL ROLE core_owner")
        connection.execute("SELECT core_act_as(account => %s, through => %s, fresh => %s, only_look => %s)", (account, through, through == "browser", only_look))
        yield connection


def make_account(connection, name):
    """-> the id of a new person: an Account that is its own and wrote itself, in the closed Group it has for itself"""
    with as_account(connection, WORKER, "signin") as c:
        [(one,)] = c.execute("SELECT id FROM core_make_account(%s, jsonb_build_object('kind', 'User', 'name', %s::text)::text)", ("person:" + name, name)).fetchall()
        c.execute("SELECT core_make_own_group(%s, true)", (one,))
    return one


def wrong_rows(connection):
    """How many rows of `inside` are not what the links say. Worked out here from the links alone, by no function of the database."""
    above, known = {}, {}
    for low, high in connection.execute("SELECT src, dst FROM link WHERE kind = 5").fetchall(): above.setdefault(low, []).append(high)

    def ways(node):        # -> {what it is in, at any depth: in how many ways}
        if node not in known:
            found = {}
            for high in above.get(node, ()):
                found[high] = found.get(high, 0) + 1
                for higher, paths in ways(high).items(): found[higher] = found.get(higher, 0) + paths
            known[node] = found
        return known[node]

    said = {(node, within, paths) for node in above for within, paths in ways(node).items()}
    return len(said ^ set(connection.execute("SELECT node, within, paths FROM inside").fetchall()))
