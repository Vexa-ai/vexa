"""Walking a repeating event's rule from date to date, within bounds.

One rule may have ``MAX_LENGTH`` and take ``MAX_STEPS``, and all the rules of one feed ``MAX_SECONDS``. An event past
one of them is ``UnreadableRule``, as one whose rule cannot be read: what is planned of it stays, and nothing new is
planned.

What a person's calendar holds is far inside. ``MAX_STEPS`` is a daily event for 2,700 years or an hourly one for a
hundred, both counted from their first date (a sixth of that or more while a deployment changes over and an event is
read both ways). ``MAX_SECONDS`` is about twenty thousand repeating events in one feed, a
fifth of them daily ones with a COUNT in the thousands, or four thousand while a deployment changes over. It is this
thread's own time, so a busy machine takes no event away."""
from __future__ import annotations

import math
import re
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator

#: The characters of one rule: more than twice what one takes that names every day of the year and every minute.
MAX_LENGTH = 5_000

#: Each step of the rule counts, and each date it gives.
MAX_STEPS = 2_000_000

MAX_SECONDS = 60.0

#: The times of day one rule may name (hours by minutes by seconds): one for every minute.
MAX_TIMES_A_DAY = 24 * 60

_TIMES_OF_DAY = re.compile(r"(?:^|;)BY(?:HOUR|MINUTE|SECOND)=([^;]*)", re.IGNORECASE)


class UnreadableRule(ValueError):
    """A repeating event whose rule cannot be read: when it happens is unknown, not never."""


class _Interval(int):
    """A rule's INTERVAL that says when it is used. The expansion adds it, or multiplies it, once a step."""

    def __new__(cls, value: int, step):
        self = super().__new__(cls, value)
        self._step = step
        return self

    def __radd__(self, other):
        self._step()
        return other + int(self)

    def __mul__(self, other):
        self._step()
        return int(self) * other


class RuleWalks:
    """The walks of one feed's rules: ``with walks.of_one_event():`` round everything done with an event's rule."""

    def __init__(self) -> None:
        self._seconds_left = MAX_SECONDS
        self._steps, self._until = 0, 0.0

    @contextmanager
    def of_one_event(self) -> Iterator[None]:
        began = time.thread_time()
        self._steps, self._until = 0, began + self._seconds_left
        try:
            self._step()
            yield
        except UnreadableRule:
            raise
        except (ValueError, TypeError, AttributeError, ArithmeticError) as e:
            raise UnreadableRule(type(e).__name__) from None
        finally:
            self._seconds_left -= time.thread_time() - began

    def _step(self) -> None:
        self._steps += 1
        # The clock is read at an event's first step and at every 16th after it: it costs as much as a step.
        if self._steps > MAX_STEPS or (self._steps % 16 == 1 and time.thread_time() > self._until):
            raise UnreadableRule("too long to walk")

    def rule(self, text: str, first: datetime):
        """The rule from its first date on, counted as it is walked."""
        from dateutil.rrule import rrulestr

        if len(text) > MAX_LENGTH:
            raise UnreadableRule("too long to read")
        if math.prod(len(set(times.split(","))) for times in _TIMES_OF_DAY.findall(text)) > MAX_TIMES_A_DAY:
            raise UnreadableRule("too many times a day")
        rule = rrulestr(text, dtstart=first)
        return rule.replace(interval=_Interval(rule._interval, self._step))

    def dates(self, rule, since: datetime) -> Iterator[datetime]:
        """The rule's dates from ``since`` on, in order."""
        for date in rule:
            self._step()
            if date >= since:
                yield date

    def has(self, rule, at: datetime) -> bool:
        date = next(self.dates(rule, at), None)
        return date is not None and not date > at
