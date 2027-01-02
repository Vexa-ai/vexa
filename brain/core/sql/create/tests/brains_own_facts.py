"""Can anybody but the three functions of brains-own-facts.sql write a Fact in the Brain's own name? Then nobody could trust what is written of who did what."""

from shared import postgres
from shared.stand import people
from shared.stand.database import fresh

THEY_WRITE = {"core_fact_of_node", "core_fact_of_link", "core_add_fact"}
FORGE = "INSERT INTO fact (node, body, source) VALUES (%s, '{\"op\": \"erase.done\"}', 'core')"


def test_only_three_functions_write_it():
    owner = fresh("own_facts").owner
    assert {name for name, in owner.execute("SELECT proname FROM pg_proc WHERE proowner = 'core_facts'::regrole")} == THEY_WRITE


def test_nobody_becomes_that_user():
    owner = fresh("own_facts").owner
    assert owner.execute("SELECT rolname FROM pg_roles WHERE NOT rolsuper AND rolname <> 'core_facts' AND pg_has_role(oid, 'core_facts', 'SET')").fetchall() == []
    assert owner.execute("SELECT rolcanlogin OR has_schema_privilege('core_facts', 'public', 'CREATE') FROM pg_roles WHERE rolname = 'core_facts'").fetchone() == (False,)


def test_a_person_cannot_forge_one_on_their_own_node():
    anna = people.id_of("Anna")
    try:
        with fresh("own_facts").as_caller(anna) as write: write.execute(FORGE, (anna,))
    except postgres.Error as no:
        if no.sqlstate == "23514": return
        raise
    raise AssertionError("Anna wrote in the Brain's name")


if __name__ == "__main__":
    for test in (test_only_three_functions_write_it, test_nobody_becomes_that_user, test_a_person_cannot_forge_one_on_their_own_node): test()
