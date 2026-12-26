"""The verdict on a whole rollout, by content: every run's launches read from the database and judged
against the default's launches of the same days."""
from __future__ import annotations

from dataclasses import dataclass, field

from vexa_meeting_api.bots.hot.autostop.thresholds import LOOK_AT
from vexa_meeting_api.bots.hot.autostop.verdict import accounts, failing, verdict
from vexa_meeting_api.bots.hot.ports import LaunchHistory
from vexa_meeting_api.bots.hot.run_shape import Run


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


async def stopped(repo: LaunchHistory, runs: list[Run], default: Run) -> Verdict:
    """The verdict on the resolved variants ``runs`` and the ``default`` run of a rollout. The launches of
    a content are those of every name it ran under, so content published again under a new name meets
    its own record."""
    out = Verdict()
    seen: set = set()
    for run in runs:
        if run.content in seen:
            continue
        seen.add(run.content)
        rows = await repo.bot_hot_launches(run.fingerprint, content=run.content, limit=LOOK_AT)
        if not rows:
            continue
        control = await _control(repo, run, default, rows)
        if why := verdict(rows, control):
            out.everyone[run.content] = why
            continue
        if of_accounts := accounts(rows):
            out.accounts[run.content] = of_accounts
        if where := failing(rows):
            out.failing[run.content] = where
    return out


async def _control(repo: LaunchHistory, run: Run, default: Run, rows: list) -> list:
    """The default's launches of the same days, so both sides met the same platforms' weather. Without
    those of accounts passed over for this variant: they run the default by verdict, not by coin."""
    if run.content == default.content:
        return []
    control = await repo.bot_hot_launches(default.fingerprint, content=default.content, limit=LOOK_AT,
                                          since=rows[-1]["launched_at"], until=rows[0]["launched_at"])
    # the launches of an account passed over go on failing, and would make the variant look better
    return [r for r in control if run.name not in ((r.get("chosen") or {}).get("stopped") or {})]
