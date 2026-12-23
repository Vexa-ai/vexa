"""The tables a meeting lives in, and the words for the state of a row.

A ``MeetingSession`` is one bot connection to a meeting; a meeting has one per launch. Each name is imported
from its file: ``statuses`` needs no SQLAlchemy, so the app starts on stand-ins without a database library.
"""
