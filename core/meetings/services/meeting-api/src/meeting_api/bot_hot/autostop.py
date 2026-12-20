"""Automatic stop: a variant that joins badly is no longer chosen.

No key and no write: meeting-api only stops CHOOSING it, from the launches already in the database, so every
replica and every restart reaches the same verdict. The launches counted are the ones whose bot reported
running exactly what it was given (a fallback to the image says nothing about the variant), and in a test room also
a bundle's that reported nothing. A meeting that is continued counts each of its launches; the pods of one Meet
respawn count as one, the last.

A verdict is on CONTENT (``Run.content``: the bundles and values, without the variant's name or match), and counts the
launches of that content under any name, so the same content published again under a new name meets its own record.
Launches recorded before the content was written count by their fingerprint only.

A verdict is worked out from the launches of the last 30 days, so it can lift itself: see README, «What a stop holds
until». Within a process it holds (store.py).

It watches JOINING, the one outcome every launch has, and for a launch whose capture bundle is not the image's, that
audio flowed within AUDIO_WITHIN_MS of the join (the bot's ``audio_ms`` / ``no_audio_ms``): one that joined and heard
nothing for that long failed. A variant that only changes transcription or names is judged by its transcripts, not here.

With ``VEXA_BOT_HOT_AUDIO_WITHIN_S`` set (seconds, held to AUDIO_WITHIN_S_BOUNDS), that window is the setting's, and a
launch is also judged WHILE it runs: a bot that says it reports the first audio (``audio_signal``) and has been in the
meeting longer than the window with no ``audio_ms`` failed, without waiting for the meeting to end. The bot sends that
report as a repeated ``active`` lifecycle event the moment audio first flows (``lifecycle/mount.py`` keeps it). Unset,
nothing is judged before the launch is over and the window is AUDIO_WITHIN_MS.

No account stops a variant for the others: in the row of failures one account counts for at most
PER_ACCOUNT, so the row is full only with three accounts in it.
The joined shares are counted per launch, and must stay apart with any one account's launches left out. An account whose own meetings fill the row
alone is passed over for that variant, until TRY_AGAIN_AFTER its last of them, or
until they are no longer among the launches read (LOOK_AT).
"""
from __future__ import annotations

import math
import os
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

TEST_ROOM_FAILURES = 3          # in a row, in test rooms
ANY_FAILURES = 15               # in a row, each in another meeting
PER_ACCOUNT = 5                 # of them, at most, from one account
SAY_AT = 8                      # in a row on one platform: an alert, no stop
MIN_LAUNCHES = 40               # on each side, before rates are compared
WORSE_BY = 0.10                 # joined share, variant under default
MIN_Z = 2.3                     # two-proportion z: about 1 chance in 100 by luck
TRY_AGAIN_AFTER = timedelta(days=7)   # an account passed over meets the variant again: one more failure passes it over for as long
LOOK_AT = 400                   # newest launches read per side
AUDIO_WITHIN_MS = 5 * 60_000    # a capture bundle that joined and heard no audio for this long failed
AUDIO_WITHIN_ENV = "VEXA_BOT_HOT_AUDIO_WITHIN_S"
AUDIO_WITHIN_S_BOUNDS = (60, 3600)    # tuning: a value outside is held to the nearer end


def audio_live_ms(env=None) -> Optional[int]:
    """The audio window, in ms, when ``VEXA_BOT_HOT_AUDIO_WITHIN_S`` turns the live judgement on; None when it is unset
    or not a whole number, which keeps the judgement at the end of a launch only."""
    raw = (os.environ if env is None else env).get(AUDIO_WITHIN_ENV, "").strip()
    try:
        seconds = int(raw)
    except ValueError:
        return None
    low, high = AUDIO_WITHIN_S_BOUNDS
    return min(max(seconds, low), high) * 1000


AUDIO_LIVE_MS = audio_live_ms()       # read once, at import: a change of the setting is a restart


def outcome(row: dict) -> Optional[bool]:
    """True: the bot was in the meeting. False: it never was. None: not the variant's doing, or not over."""
    ran, chosen = row.get("ran"), row.get("chosen") or {}
    bundles = [kind for kind in ("join", "capture") if (chosen.get(kind) or {}).get("version", "image") != "image"]
    over = row.get("status") in ("failed", "completed") and not row.get("stop_requested")
    if not ran:
        # a bot that never reported: a bundle can hang as it loads, and so can a node. In a test room it is the bundle
        return False if over and bundles and chosen.get("reason") == "test_room" and not row.get("active") else None
    if any((ran.get(kind) or {}).get("source") == "image" for kind in bundles):
        return None
    if ran.get("confirm") in ("changed", "unanswered"):
        return None                     # the bot was told, as it started, to run something else, or heard nothing
    if ran.get("joined"):
        if over and "capture" in bundles:
            return _heard(ran)
        if "capture" in bundles and _silent_too_long(row):
            return False
        return True
    return False if over else None


def _window_ms() -> int:
    return AUDIO_LIVE_MS if AUDIO_LIVE_MS is not None else AUDIO_WITHIN_MS


def _heard(ran: dict) -> bool:
    """A launch that joined with a capture bundle and is over: whether audio flowed within the window of the join. A bot
    that reported neither number (an image older than this report) or left sooner without audio is not judged by it."""
    audio, silent = ran.get("audio_ms"), ran.get("no_audio_ms")
    if isinstance(audio, int):
        return audio <= _window_ms()
    return not (isinstance(silent, int) and silent >= _window_ms())


def _silent_too_long(row: dict, now: Optional[datetime] = None) -> bool:
    """A launch that runs, joined with a capture bundle: whether it has been in the meeting longer than the window and
    reported no audio. Only with the live judgement on, and only for a bot that reports the first audio as it comes
    (``audio_signal``): an older one reports it on its next lifecycle event, which may be its last."""
    ran = row.get("ran") or {}
    joined_at = row.get("joined_at")
    if AUDIO_LIVE_MS is None or ran.get("audio_signal") is not True or not isinstance(joined_at, datetime):
        return False
    if isinstance(ran.get("audio_ms"), int):
        return ran["audio_ms"] > AUDIO_LIVE_MS
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)      # as joined_at
    return (now - joined_at).total_seconds() * 1000 >= AUDIO_LIVE_MS


def _streak(rows: list, one_per_meeting: bool) -> list:
    """The failures since the last join; ``rows`` newest first."""
    meetings: set = set()
    out: list = []
    for r in rows:
        ok = outcome(r)
        if ok is None:
            continue
        if ok:
            break
        meeting = (r["platform"], r["native_meeting_id"])
        if one_per_meeting and meeting in meetings:
            continue
        meetings.add(meeting)
        out.append(r)
    return out


def _by_account(failures: list) -> Counter:
    return Counter(r["user_id"] for r in failures)


def _why(failures: list) -> str:
    """What the meetings say they ended by: most failures are a host who lets no bot in, not the bot."""
    return ", ".join(f"{n} {reason}" for reason, n in Counter(r.get("reason") or "unknown" for r in failures).most_common())


def verdict(rows: list, control: list) -> Optional[str]:
    """Why the launches ``rows`` (newest first) stop their variant, against the default's ``control``; or None."""
    rooms = [r for r in rows if (r.get("chosen") or {}).get("reason") == "test_room"]
    row = _streak(rooms, one_per_meeting=False)
    if len(row) >= TEST_ROOM_FAILURES:
        return f"{len(row)} launches in a row did not join in a test room: {_why(row)}"
    row = _streak(rows, one_per_meeting=True)
    if sum(min(of_one, PER_ACCOUNT) for of_one in _by_account(row).values()) >= ANY_FAILURES:
        return f"{len(row)} meetings in a row were not joined: {_why(row)}"
    # rates only between launches that a coin could have put on either side
    mine = [(r["user_id"], r["platform"], ok) for r in rows
            if (r.get("chosen") or {}).get("reason") == "everyone" and (ok := outcome(r)) is not None]
    platforms = {p for _, p, _ in mine}
    a = [(u, ok) for u, _, ok in mine]
    b = [(r["user_id"], ok) for r in control if r["platform"] in platforms and (ok := outcome(r)) is not None]
    why = _worse([ok for _, ok in a], [ok for _, ok in b])
    # every launch counts the same, so an account with many weighs more: the finding must hold without any one of them
    if why and all(_worse([ok for u, ok in a if u != one], [ok for u, ok in b if u != one]) for one in {u for u, _ in a + b}):
        return why
    return None


def _worse(a: list, b: list) -> Optional[str]:
    """Whether the launches ``a`` joined clearly less often than ``b``."""
    if len(a) < MIN_LAUNCHES or len(b) < MIN_LAUNCHES:
        return None
    pa, pb = sum(a) / len(a), sum(b) / len(b)
    pooled = (sum(a) + sum(b)) / (len(a) + len(b))
    se = math.sqrt(pooled * (1 - pooled) * (1 / len(a) + 1 / len(b)))
    if pb - pa >= WORSE_BY and se > 0 and (pb - pa) / se >= MIN_Z:
        return f"joined {pa:.0%} of {len(a)} launches against the default's {pb:.0%} of {len(b)}"
    return None


def accounts(rows: list, now: Optional[datetime] = None) -> dict:
    """``{user_id: why}``: the accounts that ``rows`` (newest first) stop the variant for, and for them alone."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)      # as launched_at
    own: dict = {}
    for r in rows:
        own.setdefault(r["user_id"], []).append(r)
    streaks = {user_id: _streak(of_one, one_per_meeting=True) for user_id, of_one in own.items()}
    return {user_id: f"{len(row)} of this account's meetings in a row were not joined: {_why(row)}"
            for user_id, row in streaks.items()
            if len(row) >= ANY_FAILURES and now - row[0]["launched_at"] < TRY_AGAIN_AFTER}


def failing(rows: list) -> dict:
    """``{platform: what}``: where the newest launches all fail. A signal and no stop: a platform with few launches,
    or few accounts, takes long to fill the row that stops, and other platforms' joins end that row."""
    out: dict = {}
    for platform in {r["platform"] for r in rows}:
        row = _streak([r for r in rows if r["platform"] == platform], one_per_meeting=True)
        if len(row) >= SAY_AT:
            out[platform] = f"{len(row)} meetings in a row were not joined, of {len(_by_account(row))} account(s): {_why(row)}"
    return out


@dataclass(frozen=True)
class Verdict:
    """By content of a resolved run (``Run.content``)."""
    everyone: dict = field(default_factory=dict)     # {content: why}: stopped
    accounts: dict = field(default_factory=dict)     # {content: {user_id: why}}: passed over for these alone
    failing: dict = field(default_factory=dict)      # {content: {platform: what}}: said, not stopped

    def of(self, user_id: int) -> dict:
        """``{content: why}`` for one account's launch."""
        own = {f: whys[user_id] for f, whys in self.accounts.items() if user_id in whys}
        return {**own, **self.everyone}


async def stopped(repo, runs: list, default) -> Verdict:
    """The verdict on the resolved variants ``runs`` and the ``default`` run of a rollout, by content: the launches of a
    content are those of every name it ran under."""
    out = Verdict()
    seen: set = set()
    for run in runs:
        if run.content in seen:
            continue
        seen.add(run.content)
        rows = await repo.bot_hot_launches(run.fingerprint, content=run.content, limit=LOOK_AT)
        if not rows:
            continue
        control = []
        if run.content != default.content:
            # the default's launches of the same days, so that both sides met the same platforms' weather
            control = await repo.bot_hot_launches(default.fingerprint, content=default.content, limit=LOOK_AT,
                                                  since=rows[-1]["launched_at"], until=rows[0]["launched_at"])
            # an account passed over for this variant runs the default by verdict, not by coin: its launches there,
            # which go on failing, would make the variant look better
            control = [r for r in control if run.name not in ((r.get("chosen") or {}).get("stopped") or {})]
        why = verdict(rows, control)
        if why:
            out.everyone[run.content] = why
            continue
        if of_accounts := accounts(rows):
            out.accounts[run.content] = of_accounts
        if where := failing(rows):
            out.failing[run.content] = where
    return out
