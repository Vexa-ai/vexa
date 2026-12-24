"""How many pods a Google Meet join may use, how long to wait between them, and what follows a guest's failure.

The three numbers are part of the launch's join policy, the object that also holds the bot's knock policy
(bounds in modules/join/src/join-policy.bounds.json). The one recorded on the meeting wins
(`data.bot_hot.join_policy`), then the deployment's `VEXA_MEET_RESPAWN_*`, then the table's defaults:
3 pods, waits of 30 s and 60 s, a window of 900 s.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from vexa_meeting_api.bots.hot import BOUNDS

# What a guest pod's failure before the waiting room leads to: refused, a page with no name field, an empty
# page, a timeout, a crash. Resolved at the meeting's first spawn from its owner's bot context: the person's
# setting, else the organisation's, else the default.
#   retry_signed_in  at once, with a free company bot account
#   guest_retry      a guest again, within the pods and the window
#   fail             the meeting fails
POLICY_KEY = "guest_prelobby_failure"
RETRY_SIGNED_IN, GUEST_RETRY, FAIL = "retry_signed_in", "guest_retry", "fail"
GUEST_FAILURE_RULES = (RETRY_SIGNED_IN, GUEST_RETRY, FAIL)
DEFAULT_RULE = RETRY_SIGNED_IN


@dataclass(frozen=True)
class Policy:
    pods: int                   # bot pods per meeting, the first included; 1 turns the respawn off
    delays_s: tuple[float, ...]  # wait before pod 2, pod 3, …; the last value repeats
    window_s: float             # no pod starts later than this after the first spawn

    @property
    def enabled(self) -> bool:
        return self.pods > 1

    def delay_before(self, pod: int) -> float:
        """Wait before pod number ``pod`` (2 = the first respawn)."""
        i = max(0, min(pod - 2, len(self.delays_s) - 1))
        return self.delays_s[i]


DELAYS_ENV = "VEXA_MEET_RESPAWN_DELAYS_S"


def delays_ms(raw: Optional[str]) -> Optional[list[int]]:
    """``VEXA_MEET_RESPAWN_DELAYS_S`` in milliseconds, None when it is empty. ValueError, which names the setting
    and not its value, for anything but seconds from 0 to 300, separated by commas."""
    if not (raw or "").strip():
        return None
    try:
        parsed = [int(round(float(x) * 1000)) for x in raw.split(",")]
    except (ValueError, OverflowError):      # «inf» is a float
        parsed = [-1]
    if not all(0 <= d <= 300_000 for d in parsed):
        raise ValueError(f"{DELAYS_ENV} must be numbers of seconds from 0 to 300, separated by commas")
    return parsed


def env_policy(env: Optional[Mapping[str, str]] = None) -> dict:
    """The deployment's respawn env (VEXA_MEET_RESPAWN_*), as join_policy ``google_meet`` fields.
    A count or a window that is not a number inside the bounds is left out; delays that cannot be read raise."""
    env = os.environ if env is None else env

    def num(name: str, lo: int, hi: int) -> Optional[int]:
        raw = (env.get(name) or "").strip()
        try:
            v = int(raw)
        except ValueError:
            return None
        return v if lo <= v <= hi else None

    out: dict = {}
    pods = num("VEXA_MEET_RESPAWN_PODS", 1, 5)
    if pods is not None:
        out["respawnPods"] = pods
    window = num("VEXA_MEET_RESPAWN_WINDOW_S", 60, 1800)
    if window is not None:
        out["respawnWindowMs"] = window * 1000
    delays = delays_ms(env.get(DELAYS_ENV))
    if delays is not None:
        out["respawnDelaysMs"] = delays
    return out


def policy(hot: Optional[Mapping[str, Any]] = None) -> Policy:
    """The respawn policy of a launch: the ``google_meet`` respawn fields of its hot join_policy
    (``data.bot_hot``, already held to the bounds), else the deployment's env, else the defaults."""
    given = ((hot or {}).get("join_policy") or {}).get("google_meet") or {}
    env = env_policy()

    def pick(k: str):
        return given[k] if k in given else env[k] if k in env else BOUNDS["google_meet"][k]["default"]

    return Policy(pods=int(pick("respawnPods")),
                  delays_s=tuple(d / 1000 for d in pick("respawnDelaysMs")) or (0.0,),
                  window_s=pick("respawnWindowMs") / 1000)


def launch_policy(data: Optional[Mapping[str, Any]]) -> Policy:
    """The respawn policy recorded for the meeting's launch."""
    return policy((data or {}).get("bot_hot"))


def rule_of(value: Any) -> str:
    """A stored policy value, or the default for anything else (unset, unknown, a typo)."""
    v = str(value or "").strip().lower()
    return v if v in GUEST_FAILURE_RULES else DEFAULT_RULE


def guest_failure_rule(block: Mapping[str, Any]) -> str:
    """The rule this meeting resolved at its first spawn (``block["rule"]``); a block written before the
    policy existed reads the default."""
    return rule_of(block.get("rule"))
