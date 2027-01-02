"""The database, three ways: a stand-in that answers by the examples of the contract, a real and empty one, and a story in a text played on that."""

from shared.stand.database.real import fresh
from shared.stand.database.stand_in import Refused, StandInDatabase
from shared.stand.database.story import play

__all__ = ["Refused", "StandInDatabase", "fresh", "play"]
