"""Time in a named zone: the local day and clock of a moment, and the moment of a local day and clock.

A zone is a name of the zone database ("Europe/Lisbon"), never an offset. An unknown name is no zone: None, never a guess.
Where the clock moves ahead, a local time that does not exist is the moment as far past the gap as it was into it (02:30 on a day that
skips 02:00 to 03:00 is 03:30). Where the clock moves back, a local time that comes twice is the first of the two. So one local day and
clock is always exactly one moment."""

import datetime
import re
import zoneinfo

NAME = re.compile(r"^[A-Z][A-Za-z0-9_+-]{0,31}(/[A-Z][A-Za-z0-9_+-]{0,31}){0,2}\Z")
CLOCK = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]\Z")
DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


def zone(name):
    """the zone of that name, or None"""
    if not isinstance(name, str) or not NAME.match(name): return None
    try: return zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError): return None


def local(seconds, z):
    """the local date and time of a moment (Unix seconds) in the zone z"""
    return datetime.datetime.fromtimestamp(seconds, z)


def moment(day, clock, z):
    """the moment (Unix seconds) of a local date and "HH:MM" in the zone z"""
    h, m = clock.split(":")
    return int(datetime.datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=z).timestamp())   # fold 0: the first of two, past a gap


def date_of(text):
    """the date a text such as "2026-10-25" names, or None"""
    if not isinstance(text, str) or not DAY.match(text): return None
    try: return datetime.date.fromisoformat(text)
    except ValueError: return None
