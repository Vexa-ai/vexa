"""How long does the database hold what a copy of the API held whose machine is gone? That copy may have been the one that leads, and while it does, no change gets its number."""

import os

from shared.stand.database import fresh

NOTICED_IN = 60                                # seconds: as long as a machine that stops in order takes


def test_the_database_soon_notices_that_a_copy_is_gone():
    owner = fresh("gone").owner                # a copy of the one that was made, where it is said: PostgreSQL does not copy it
    said = dict(line.split("=", 1) for line, in owner.execute("""
        SELECT unnest(s.setconfig) FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase WHERE s.setrole = 'core_app'::regrole AND d.datname = %s""", ("stand_first_all" + os.environ.get("RUN_TAG", ""),)))
    idle, between, often, unheard = (int(said["tcp_" + name].rstrip("s")) for name in ("keepalives_idle", "keepalives_interval", "keepalives_count", "user_timeout"))
    assert idle + between * often <= NOTICED_IN and 0 < unheard <= NOTICED_IN, said


if __name__ == "__main__": test_the_database_soon_notices_that_a_copy_is_gone()
