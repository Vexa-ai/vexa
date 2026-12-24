"""Loops that keep bots honest: every meeting reaches an end, planned meetings get their bot,
queued requests are admitted, and a bot's own Redis user and browser session do not outlive it.

Each function returns one pass for `background.LOOPS` to repeat, or None when there is nothing
for it to do on this deployment.
"""
from __future__ import annotations

import logging
from typing import Optional

from vexa_meeting_api.boot.parts import BootParts, Pass
from vexa_meeting_api.boot.status_frames import status_publisher
from vexa_meeting_api.bots import authority
from vexa_meeting_api.bots.lifecycle import reconcile as sweeps
from vexa_meeting_api.bots.lifecycle.status import TransitionSource
from vexa_meeting_api.doors.outbound.workspace_roles import workspace_roles_from_env
from vexa_meeting_api.bots.spawn import admission_queue as queue
from vexa_meeting_api.bots.spawn import booking
from vexa_meeting_api.bots.spawn.auto_join import sweep as auto_join_sweep
from vexa_meeting_api.bots.spawn.bot_context import bot_context_fetcher
from vexa_meeting_api.bots.spawn.request_bot import admit_queued_request
from vexa_meeting_api.bots.spawn.respawn_sweep import EveryAccountBusy, respawn_due

log = logging.getLogger("meeting_api.entrypoint")


def reconcile(parts: BootParts) -> Optional[Pass]:
    """Bring every meeting whose bot is gone to an end, and remove workloads left behind.

    Four sweeps in order: any stale non-terminal meeting; meetings stuck in `stopping`, as the
    backstop that also kills an orphan workload; meetings that never started; workloads with no
    meeting. A meeting whose workload is still alive is never ended here, however quiet.
    """
    s, repo, runtime = parts.settings.loops, parts.meeting_repo, parts.runtime
    if not hasattr(repo, "list_stale_stopping"):
        return None
    apply_lifecycle_event = parts.app.state.apply_lifecycle_event

    async def end_meeting(body: dict) -> int:
        # In process, through the same entry a bot's callback takes, so the status machine, the
        # webhook and the live status frame all fire as they do for a bot. A sweep only ends a
        # meeting after its own evidence, so the end lands even where the machine's record is
        # behind the row.
        status_code, _ = await apply_lifecycle_event(
            body,
            transition_source=TransitionSource.RUNTIME_DESTROY,
            force_terminal_on_destroy=True,
        )
        return status_code

    async def one_pass() -> None:
        if hasattr(repo, "list_stale_nonterminal"):
            await sweeps.reconcile_stale_nonterminal_sweep(
                repo, runtime, end_meeting,
                stop_grace=s.stop_grace, active_grace=s.active_grace, log=log,
                preactive_grace=s.preactive_grace, untracked_grace=s.untracked_grace)
        await sweeps.reconcile_stale_stopping_sweep(
            repo, runtime, end_meeting, stop_grace=s.stop_grace, log=log)
        await sweeps.unstarted_sweep(repo, runtime, end_old=s.end_old_unstarted, log=log)
        await sweeps.workloads_left_sweep(repo, runtime, log=log)

    return one_pass


def service_authority(parts: BootParts) -> Optional[Pass]:
    """Ask the operator's authority again about every running bot and tear down what it now denies.
    None when no authority is configured."""
    if not getattr(parts.service_authority, "configured", False) or not _can_spawn(parts):
        return None

    async def one_pass() -> None:
        observation = await authority.run_service_authority_sweep(
            parts.meeting_repo, parts.runtime, parts.service_authority)
        if observation.faults:
            log.warning("service-authority sweep faults=%s decisions=%s teardowns_confirmed=%s",
                        observation.faults, observation.decisions, observation.teardowns_confirmed)

    return one_pass


def auto_join(parts: BootParts) -> Optional[Pass]:
    """Send a bot to every planned meeting whose time has come and whose auto-join is on, through
    the same flow POST /bots runs.

    Outside a request nobody injected the caller's bot ceiling, so the pass asks identity for it.
    With no identity edge configured the pass refuses to spawn unless AUTO_JOIN_ALLOW_UNCAPPED is set.
    """
    if not _can_spawn(parts, "list_scheduled_meetings"):
        return None
    s, creds = parts.settings.loops, parts.settings.credentials
    fetch_bot_context = bot_context_fetcher(creds.identity_url, creds.internal_secret)
    publish_status = status_publisher(parts.redis)

    async def one_pass() -> None:
        await auto_join_sweep.auto_join_tick(
            parts.meeting_repo, parts.runtime,
            authority=parts.service_authority,
            fetch_bot_context=fetch_bot_context,
            publish_status=publish_status,
            lead_s=s.auto_join_lead, grace_s=s.auto_join_grace,
            retry_backoff_s=s.auto_join_retry_backoff,
            token_secret=creds.token_secret,
            redis_url=parts.settings.stores.redis_url,
            redis_grant=parts.redis_grant,
            allow_uncapped=s.auto_join_allow_uncapped,
            deployment_block=parts.settings.auto_join_block,
        )

    return one_pass


def meet_respawn(parts: BootParts) -> Optional[Pass]:
    """Google Meet refused a bot's knock: join again from a new pod, signed in where the person
    has a bot account for it."""
    if not _can_spawn(parts, "list_meet_respawns"):
        return None

    async def signed_in_account(row):
        asked = []      # the accounts this person may use: a free one is taken as soon as it is found

        async def load(account):
            asked.append(account["id"])
            return await parts.meeting_repo.count_active_by_userdata(f"bot-account:{account['id']}")

        if parts.bot_accounts is None:
            return None
        account = await parts.bot_accounts.resolve_for_spawn(
            row["user_id"], row["platform"], "default", room="needs_sign_in", load=load)
        if account is None and asked:
            raise EveryAccountBusy()
        return account

    async def one_pass() -> None:
        await respawn_due(
            parts.meeting_repo, parts.runtime,
            authority=parts.service_authority,
            token_secret=parts.settings.credentials.token_secret,
            redis_url=parts.settings.stores.redis_url,
            redis_grant=parts.redis_grant,
            resolve_account=signed_in_account,
        )

    return one_pass


def booking_warm(parts: BootParts) -> Optional[Pass]:
    """Count the planned bots that start soon, for /metrics. None when the deployment warms nothing."""
    if booking.warm_ahead_s() is None or not hasattr(parts.meeting_repo, "list_scheduled_meetings"):
        return None

    async def one_pass() -> None:
        await booking.warm_tick(parts.meeting_repo)

    return one_pass


def admission_queue(parts: BootParts) -> Optional[Pass]:
    """Admit the request at the head of each caller's queue once they are under their ceiling, and
    end those that waited too long."""
    if not _can_spawn(parts, "list_queued_heads"):
        return None
    roles = workspace_roles_from_env()
    keys = queue.api_keys_from_env()

    async def admit(row):
        return await admit_queued_request(
            parts.meeting_repo, parts.runtime, row,
            workspace_roles=roles,
            api_keys=keys,
            bot_accounts=parts.bot_accounts,
            authority=parts.service_authority,
            redis_grant=parts.redis_grant,
        )

    async def one_pass() -> None:
        await queue.admit_tick(parts.meeting_repo, admit)

    return one_pass


def bot_redis_restore(parts: BootParts) -> Optional[Pass]:
    """Redis keeps no ACL user across a restart: define every live bot's user again. Its password
    is derived, so the URL the bot already holds works again unchanged.
    None when bots share the service's Redis user."""
    if parts.bot_redis is None:
        return None

    async def one_pass() -> None:
        restored = await parts.bot_redis.restore_if_restarted()
        if restored:
            log.warning("redis lost %d bot user(s) (a restart?) — defined again", restored)

    return one_pass


def bot_accounts_reaper(parts: BootParts) -> Optional[Pass]:
    """Close browser sessions and sign-in checks past their expiry and stop their workloads.
    None on a deployment with no bot-account store."""
    if not getattr(parts.bot_accounts, "configured", False):
        return None

    async def one_pass() -> None:
        reaped = await parts.bot_accounts.reap()
        if reaped:
            log.info("closed %d expired browser session(s)/check(s)", reaped)

    return one_pass


def _can_spawn(parts: BootParts, asks: Optional[str] = None) -> bool:
    """There is a runtime, and a repository that can answer what the loop asks of it."""
    return parts.runtime is not None and parts.meeting_repo is not None \
        and (asks is None or hasattr(parts.meeting_repo, asks))
