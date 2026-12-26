"""What the Meet respawn is told of the person's bot accounts: one, none, or every one busy."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from vexa_meeting_api.boot import loops_bots
from vexa_meeting_api.bots.bot_accounts.settings import account_meeting_cap
from vexa_meeting_api.bots.spawn.respawn_sweep import EveryAccountBusy


class _Accounts:
    """`resolve_for_spawn` over a list: the first account with room."""

    def __init__(self, *accounts):
        self.accounts = accounts

    async def resolve_for_spawn(self, user_id, platform, choice, *, room, load):
        for account in self.accounts:
            if await load(account) < account_meeting_cap():
                return account
        return None


async def _resolver(monkeypatch, accounts, live):
    """The resolver the loop hands to the sweep."""
    async def count(_path):
        return live

    given = {}

    async def respawn_due(_repo, _runtime, **kw):
        given.update(kw)
    monkeypatch.setattr(loops_bots, "respawn_due", respawn_due)
    monkeypatch.setattr(loops_bots, "_can_spawn", lambda parts, port: True)
    parts = SimpleNamespace(
        bot_accounts=accounts, meeting_repo=SimpleNamespace(count_active_by_userdata=count), runtime=None,
        service_authority=None, redis_grant=None,
        settings=SimpleNamespace(credentials=SimpleNamespace(token_secret="s"), stores=SimpleNamespace(redis_url="r")))
    await loops_bots.meet_respawn(parts)()
    return given["resolve_account"]


ROW = {"user_id": 7, "platform": "google_meet"}


async def test_every_account_full_is_busy(monkeypatch):
    resolve = await _resolver(monkeypatch, _Accounts({"id": "a"}, {"id": "b"}), live=account_meeting_cap())
    with pytest.raises(EveryAccountBusy):
        await resolve(ROW)


@pytest.mark.parametrize("accounts", [None, _Accounts()])
async def test_no_account_is_none(monkeypatch, accounts):
    assert await (await _resolver(monkeypatch, accounts, live=0))(ROW) is None


async def test_a_free_account_is_answered(monkeypatch):
    assert await (await _resolver(monkeypatch, _Accounts({"id": "a"}), live=0))(ROW) == {"id": "a"}
