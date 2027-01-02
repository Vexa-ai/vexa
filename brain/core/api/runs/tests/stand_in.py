"""The database that the tests of this folder ask, and the one moment at which all of them stand."""

import datetime

from core.api.request import outside
from shared.stand.database import StandInDatabase

NOW = datetime.datetime(2030, 1, 7, 9, 0, tzinfo=datetime.timezone.utc)


def use(**told):
    """told: name of a function -> its rows, or what gives them."""
    database = StandInDatabase(**told)
    outside.use(outside.Outside(database=database, clock=NOW.timestamp))
    return database
