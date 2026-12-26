"""A sign-in browser whose start got no answer is deleted, since the runtime may still start it."""
from types import SimpleNamespace

import httpx
import pytest

from vexa_meeting_api.bots.bot_accounts.browser_workload import start_browser
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused


class _SilentRuntime:
    def __init__(self):
        self.deleted = []

    async def create_workload(self, spec):
        raise httpx.ReadTimeout("runtime did not answer")

    async def delete_workload(self, workload_id):
        self.deleted.append(workload_id)


async def test_a_start_with_no_answer_deletes_its_workload():
    runtime = _SilentRuntime()
    with pytest.raises(BotAccountRefused) as refused:
        await start_browser(SimpleNamespace(runtime=runtime), "browser-1", {"mode": "sign_in"}, lifetime_s=600)
    assert refused.value.status == 502
    assert runtime.deleted == ["browser-1"]
