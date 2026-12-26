"""MIGRATION-0014/0015 under service logins: the start gives the new tables only to logins that may change
meetings, gives nothing on a second start, and stops before any change when it lacks a right."""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from vexa_identity.schema.errors import SchemaRightMissing
from vexa_identity.schema.hold_rights import made_here
from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema_sync

from conftest import requires_docker

pytestmark = requires_docker

LOGINS = ("hr_idn", "hr_mapi", "hr_ro", "hr_upd", "hr_del", "hr_tomb")
NEW = ("legal_holds", "retention_policies", "read_log")


def _run(engine, statement, **values):
    with engine.begin() as conn:
        done = conn.execute(text(statement), values)
        return list(done) if done.returns_rows else []


@pytest.fixture()
def logins(pg_url):
    root = create_engine(pg_url)
    Base.metadata.drop_all(root)
    for statement in ("DROP FUNCTION IF EXISTS refuse_held_meeting_delete() CASCADE",
                      "DROP FUNCTION IF EXISTS read_log_keep_rows() CASCADE",
                      "DROP FUNCTION IF EXISTS meeting_held(integer, integer, text)",
                      "DROP FUNCTION IF EXISTS account_held(integer)",
                      "DROP FUNCTION IF EXISTS meeting_event_time(jsonb, timestamp, timestamp) CASCADE"):
        _run(root, statement)
    for name in LOGINS:
        _run(root, f"DROP OWNED BY {name}") if _run(root, "SELECT 1 FROM pg_roles WHERE rolname = :n", n=name) else None
        _run(root, f"DROP ROLE IF EXISTS {name}")
        _run(root, f"CREATE ROLE {name} LOGIN PASSWORD 'pw' NOSUPERUSER")
    _run(root, "GRANT CREATE, USAGE ON SCHEMA public TO hr_idn")
    _run(root, "GRANT USAGE ON SCHEMA public TO hr_mapi, hr_ro, hr_upd, hr_del, hr_tomb")
    url = make_url(pg_url)
    engines = {name: create_engine(url.set(username=name, password="pw")) for name in LOGINS}
    engines["root"] = root
    yield engines
    for engine in engines.values():
        engine.dispose()


def _acl(engine):
    return {t: sorted(_run(engine, "SELECT grantee::regrole::text, privilege_type FROM pg_class, "
                                   "aclexplode(relacl) WHERE oid = to_regclass(:t)", t=t)) for t in NEW}


def _older_database(engines):
    """As 0.15.3 left it: meetings and the rest made by identity, no hold or read-log tables."""
    ensure_schema_sync(engines["hr_idn"], Base)
    for t in NEW:
        _run(engines["hr_idn"], f"DROP TABLE {t}")
    _run(engines["hr_idn"], "GRANT SELECT, INSERT, UPDATE, DELETE ON meetings TO hr_mapi")
    _run(engines["hr_idn"], "GRANT SELECT ON meetings TO hr_ro")
    _run(engines["hr_idn"], "GRANT SELECT, INSERT, UPDATE ON meetings TO hr_upd")   # writes meetings, deletes no words
    _run(engines["hr_idn"], "GRANT SELECT, DELETE ON meetings TO hr_del")            # deletes plans only
    _run(engines["hr_idn"], "GRANT SELECT, INSERT, UPDATE ON meetings TO hr_tomb")   # meeting-api without DELETE
    _run(engines["hr_idn"], "GRANT SELECT, DELETE ON transcriptions TO hr_tomb")     # on meetings: words, kept row


def test_rights_follow_meetings_and_a_reader_gains_nothing(logins):
    _older_database(logins)
    ensure_schema_sync(logins["hr_idn"], Base)
    acl = _acl(logins["root"])
    mapi = {t: sorted(p for g, p in acl[t] if g == "hr_mapi") for t in NEW}
    assert mapi == {"legal_holds": ["INSERT", "SELECT", "UPDATE"],
                    "retention_policies": ["DELETE", "INSERT", "SELECT", "UPDATE"],
                    "read_log": ["DELETE", "INSERT", "SELECT"]}
    for t in NEW:
        assert not [g for g, _ in acl[t] if g in ("hr_ro", "hr_upd", "-", "PUBLIC")]
    of = lambda who: {t: sorted(p for g, p in acl[t] if g == who) for t in NEW}  # noqa: E731
    assert of("hr_del") == {"legal_holds": ["SELECT"], "retention_policies": ["DELETE", "SELECT"],
                            "read_log": ["DELETE", "SELECT"]}
    assert of("hr_tomb") == {"legal_holds": ["INSERT", "SELECT", "UPDATE"],
                             "retention_policies": ["INSERT", "SELECT", "UPDATE"], "read_log": ["INSERT", "SELECT"]}
    sequence = _run(logins["root"], "SELECT pg_get_serial_sequence('legal_holds', 'id')")[0][0]
    assert _run(logins["root"], "SELECT has_sequence_privilege('hr_mapi', :s, 'USAGE'), "
                                "has_sequence_privilege('hr_ro', :s, 'USAGE')", s=sequence)[0] == (True, False)
    _run(logins["hr_mapi"], "INSERT INTO legal_holds (scope, target, reason, placed_by, placed_as) "
                            "VALUES ('meeting', '1', 'case', 1, 'operator')")
    assert _run(logins["hr_mapi"], "SELECT count(*) FROM legal_holds")[0][0] == 1


def test_a_second_start_changes_nothing_and_a_taken_right_stays_taken(logins):
    _older_database(logins)
    ensure_schema_sync(logins["hr_idn"], Base)
    _run(logins["hr_idn"], "REVOKE UPDATE ON legal_holds FROM hr_mapi")
    before = _acl(logins["root"])
    ensure_schema_sync(logins["hr_idn"], Base)
    assert _acl(logins["root"]) == before


def test_a_missing_trigger_right_stops_the_start_with_nothing_changed(logins):
    _older_database(logins)
    _run(logins["root"], "DROP TRIGGER IF EXISTS meetings_legal_hold ON meetings")
    _run(logins["root"], "ALTER TABLE meetings OWNER TO hr_mapi")
    with pytest.raises(SchemaRightMissing, match=r"TRIGGER on table meetings.*GRANT TRIGGER ON meetings TO hr_idn"):
        ensure_schema_sync(logins["hr_idn"], Base)
    assert _run(logins["root"], "SELECT to_regclass('legal_holds'), to_regclass('read_log')")[0] == (None, None)
    _run(logins["hr_mapi"], "GRANT TRIGGER ON meetings TO hr_idn")
    ensure_schema_sync(logins["hr_idn"], Base)
    assert _run(logins["root"], "SELECT has_table_privilege('hr_mapi', 'legal_holds', 'SELECT')")[0][0] is True


def test_a_function_owned_by_another_login_stops_the_start(logins):
    ensure_schema_sync(logins["root"], Base)
    with pytest.raises(SchemaRightMissing, match=r"ALTER FUNCTION meeting_event_time"):
        ensure_schema_sync(logins["hr_idn"], Base)


def test_tables_made_without_rights_stay_so_and_readiness_names_the_statement(logins):
    """Tables made by a start that gave no rights: this start gives none, and meeting-api's readiness says
    which statement its login needs; once the owner gives it, it is ready."""
    from vexa_shared.meeting_tables.legal_hold import HOLD_TABLES_READABLE

    _older_database(logins)
    ensure_schema_sync(logins["hr_idn"], Base)
    for t in NEW:
        _run(logins["hr_idn"], f"REVOKE ALL ON {t} FROM hr_mapi")
    _run(logins["hr_idn"], "REVOKE ALL ON SEQUENCE legal_holds_id_seq FROM hr_mapi")
    ensure_schema_sync(logins["hr_idn"], Base)
    ready, reason = _run(logins["hr_mapi"], HOLD_TABLES_READABLE)[0]
    assert ready is False
    assert "cannot read legal_holds and retention_policies" in reason
    statements = reason.split("gives: ", 1)[1].split("; ")
    assert statements == ["GRANT SELECT, INSERT, UPDATE ON legal_holds TO hr_mapi",
                          "GRANT SELECT, INSERT, UPDATE, DELETE ON retention_policies TO hr_mapi",
                          "GRANT USAGE, SELECT ON SEQUENCE public.legal_holds_id_seq TO hr_mapi",
                          "GRANT SELECT, INSERT, DELETE ON read_log TO hr_mapi"]
    for statement in statements:
        _run(logins["hr_idn"], statement)
    assert tuple(_run(logins["hr_mapi"], HOLD_TABLES_READABLE)[0]) == (True, None)
    assert tuple(_run(logins["hr_ro"], HOLD_TABLES_READABLE)[0])[0] is False
    ready, reason = _run(logins["hr_upd"], HOLD_TABLES_READABLE)[0]
    assert ready is False and "gave it none" in reason
    assert "GRANT SELECT, INSERT, UPDATE ON legal_holds TO hr_upd" in reason
    assert _run(logins["root"], "SELECT has_table_privilege('hr_mapi', 'read_log', 'INSERT')")[0][0] is True


def test_only_the_transaction_that_made_a_table_grants_on_it(logins):
    """Of two starts at once, the one that finds a table another start made and committed grants nothing."""
    _older_database(logins)
    with logins["hr_idn"].begin() as conn:
        assert made_here(conn) == set()
        Base.metadata.tables["legal_holds"].create(conn)
        conn.execute(text("ALTER TABLE legal_holds ADD COLUMN probe integer"))
        assert made_here(conn) == {"legal_holds"}
    with logins["hr_idn"].begin() as conn:
        conn.execute(text("ALTER TABLE legal_holds DROP COLUMN probe"))
        assert made_here(conn) == set()
    ensure_schema_sync(logins["hr_idn"], Base)
    acl = _acl(logins["root"])
    assert not [g for g, _ in acl["legal_holds"] if g == "hr_mapi"]
    assert sorted(p for g, p in acl["retention_policies"] if g == "hr_mapi") == ["DELETE", "INSERT", "SELECT", "UPDATE"]
