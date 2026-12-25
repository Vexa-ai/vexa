"""The start of a bot, as its ordered steps, for ``POST /bots``, the calendar's bots and a Meet respawn;
and the same start run again for a request that waited in the queue.

Everything that can refuse does so before the row is written. After that a failure ends the row with its
reason, and a stop that lands during the start wins. Each step is a file of ``steps/``; the collaborators
come in as ports, so the same flow runs on Postgres and the runtime or on the stand-ins of ``fakes/``.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

from vexa_meeting_api.bots import transcription_language as tlang
from vexa_meeting_api.bots.authority import AllowAllServiceAuthority, ServiceAuthorityUnreachable
from vexa_meeting_api.bots.spawn import admission_queue, admission_recheck, bot_context as identity
from vexa_meeting_api.bots.spawn.errors import AuthSessionBusy, MaxBotsExceeded, StartsBusy
from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.steps import (
    SpawnRequest, ask_authority, bot_invocation, bot_redis_url, bot_workload, chat_the_bot_can_use,
    choose_hot_launch, forget_source_of, grant_source, hold_leave_times,
    launch_workload, meeting_link, meeting_to_continue, meeting_token_seconds, participant_audio,
    refuse_busy_session, refuse_if_stopped,
    resolve_bot_account, run_facts, seat_cap, sign_in, started_response, take_seat, tear_down_if_stopped,
    transcription_backend, transcription_language,
)
from vexa_meeting_api.bots.voice import bots_have_a_voice
from vexa_meeting_api.machinery.infra import features

#: The feature whose voice notes keep their owner's ``in_person`` setting from their start.
ROOM_VOICES = "room_voices"
from vexa_meeting_api.bots.workloads import QuotaExceeded, RuntimeClient


async def request_bot(repo: MeetingRepo, runtime: RuntimeClient, *, authority: Any = None, **asked: Any) -> dict:
    """Start a bot and return its meeting as api.v1 MeetingResponse: ``requested``, or ``queued``.

    ``asked`` is what ``SpawnRequest`` lists; ``authority`` is the operator's say on each run, all allowed
    by default. Raises the typed failures of ``errors.py`` and its steps; the route's table says which
    status each becomes.
    """
    ask = SpawnRequest(**asked)
    if not bots_have_a_voice():     # every start comes through here: a request, the queue, a respawn, the calendar
        ask = replace(ask, voice_agent_enabled=False)

    # Read and refuse. Nothing is written until every answer below is in.
    asked_language = tlang.spawn_tier(ask.language, ask.allowed_languages)
    ask = ask.checked()
    link = await meeting_link(ask)
    hot = await choose_hot_launch(repo, ask)
    ask, leave_times_held = hold_leave_times(ask, hot)
    context = await identity.fetch_bot_context(ask.user_id)
    cap = await seat_cap(repo, ask, context)
    backend = await transcription_backend(identity.transcription_from_context(context),
                                          transcribe=ask.transcribe_enabled, user_id=ask.user_id)
    ask = replace(ask, bot_name=ask.bot_name or identity.bot_name_from_context(context))
    language = await transcription_language(repo, context, asked_language, user_id=ask.user_id)
    signed_in = sign_in(ask)
    ask, chat_unavailable = chat_the_bot_can_use(ask, signed_in)
    sound = participant_audio(ask, context, signed_in)
    reused = await meeting_to_continue(repo, ask)
    await refuse_busy_session(repo, signed_in, reused, user_id=ask.user_id)

    # Admit. The run has its identity before a row or a workload exists.
    session_uid = str(uuid.uuid4())
    admitted = await ask_authority(repo, authority or AllowAllServiceAuthority(), ask, session_uid=session_uid,
                                   transcription_provider=backend.provider, reused=reused,
                                   bot_context=context, cap=cap)

    # Write. The row and its session are there before the workload: the bot's callbacks and uploads find
    # their meeting by the session, whatever becomes of the call to the runtime.
    facts = run_facts(ask, language=language, provider=backend.provider, authority=admitted.record,
                      signed_in=signed_in, hot=hot, bot_context=context, chat_unavailable=chat_unavailable,
                      leave_times_held=leave_times_held, participant_audio=sound)
    if ask.is_voice_note and features.named(ROOM_VOICES):
        facts = replace(facts, in_person=await identity.in_person_of(ask.user_id))
    seat = await take_seat(repo, runtime, ask, facts, session_uid=session_uid, stored_url=link.stored, cap=cap,
                           reused=reused, account_full=admitted.account_full, bot_context=context)
    if seat.queued:
        return seat.row
    hot.remembered()
    row, meeting_id = seat.row, seat.row["id"]

    # Launch. From here a failure ends the row with its reason, and an official source hears of it.
    token_sec = meeting_token_seconds(ask, hot)
    redis_url = await bot_redis_url(repo, ask, session_uid=session_uid, meeting_id=meeting_id, token_sec=token_sec)
    ask = await grant_source(repo, ask.source_grants, ask, meeting_id=meeting_id, session_uid=session_uid,
                             meeting_url=link.join)
    try:
        invocation = bot_invocation(ask, meeting_id=meeting_id, session_uid=session_uid, redis_url=redis_url,
                                    link=link, backend=backend, language=language, signed_in=signed_in,
                                    bot_context=context, token_sec=token_sec, participant_audio=sound)
        await refuse_if_stopped(repo, meeting_id, row.get("status"), user_id=ask.user_id)
        if ask.respawn_of is not None:      # every other row got its session in its own transaction
            await repo.create_session(meeting_id=meeting_id, session_uid=session_uid)
        workload = bot_workload(ask, row, session_uid=session_uid, invocation=invocation, hot=hot)
        row, workload_id = await launch_workload(repo, runtime, workload, meeting_id=meeting_id, user_id=ask.user_id,
                                                 fail_row=ask.respawn_of is None)
        await tear_down_if_stopped(repo, runtime, meeting_id, session_uid=session_uid, workload_id=workload_id,
                                   user_id=ask.user_id)
    except Exception:
        if ask.source is not None:
            await forget_source_of(repo, ask.source_grants, meeting_id, run=session_uid)
        raise
    return await started_response(repo, ask, row, continued=reused is not None)


async def admit_queued_request(repo: MeetingRepo, runtime: RuntimeClient, row: dict, *,
                               workspace_roles: Any = None, api_keys: Any = None,
                               bot_accounts: Any = None, **spawn: Any) -> dict:
    """Run a queued request's start again on its row (the sweep of ``admission_queue.py``).

    What the request was allowed when it was made is asked again now: the API key that made it is
    still live (``api_keys``), the requester can still write to the meeting's workspace
    (``workspace_roles``), the bot account is resolved again from the caller's choice with every rule
    the route applies (``bot_accounts``), and the account's cap and ceiling are read from identity's
    bot-context (in ``request_bot``). A check that fails raises ``admission_queue.Refused``. Raises ``admission_queue.StillQueued`` while its
    account has no free seat, the runtime has no room, or identity or the deciding service cannot
    answer, and ``admission_queue.LeftForAFailedStart`` when such a refusal came after the row left the
    queue; any other refusal
    is final for that request. ``spawn`` carries the deployment wiring the sweep holds (authority,
    token secret, Redis URL and grant)."""
    from vexa_meeting_api.bots.bot_accounts import BotAccountRefused

    data = row.get("data") or {}
    replay = data.get(admission_queue.REQUEST_KEY)
    if not isinstance(replay, dict):
        raise ValueError("the queued request has nothing to start from")
    user_id = row["user_id"]
    await admission_recheck.check_key(
        api_keys if api_keys is not None else admission_recheck.api_keys_from_env(),
        user_id, replay.get("key_id"))
    if data.get("workspace_id"):
        if workspace_roles is None:
            from vexa_meeting_api.doors.outbound.workspace_roles import workspace_roles_from_env
            workspace_roles = workspace_roles_from_env()
        await admission_recheck.check_workspace(workspace_roles, user_id, data.get("workspace_id"))
    native_meeting_id = row.get("native_meeting_id") or row.get("platform_specific_id")
    try:
        bot_account = await resolve_bot_account(
            repo, bot_accounts, user_id, row["platform"], native_meeting_id, replay.get("bot_account_choice"))
    except BotAccountRefused as e:
        raise admission_queue.Refused("bot_account_unavailable") from e
    try:
        return await request_bot(
            repo, runtime,
            user_id=row["user_id"],
            platform=row["platform"],
            native_meeting_id=native_meeting_id,
            bot_name=replay.get("bot_name"),
            passcode=replay.get("passcode"),
            meeting_url=replay.get("meeting_url"),
            teams_base_host=replay.get("teams_base_host"),
            language=replay.get("language"),
            allowed_languages=replay.get("allowed_languages"),
            task=replay.get("task"),
            transcription_tier=replay.get("transcription_tier") or "realtime",
            recording_enabled=bool(replay.get("recording_enabled", False)),
            transcribe_enabled=bool(replay.get("transcribe_enabled", True)),
            automatic_leave=replay.get("automatic_leave"),
            voice_agent_enabled=replay.get("voice_agent_enabled") is True,
            chat_notice=replay.get("chat_notice"),
            chat_notice_first=replay.get("chat_notice_first"),
            chat_stop_words=replay.get("chat_stop_words"),
            chat_leave_out_words=replay.get("chat_leave_out_words"),
            participant_audio=replay.get("participant_audio"),
            workspace_id=data.get("workspace_id"),
            room_principal=data.get("room_principal"),
            webhook_url=data.get("webhook_url"),
            webhook_secret=data.get("webhook_secret"),
            webhook_events=data.get("webhook_events"),
            bot_account=bot_account,
            bot_account_choice=replay.get("bot_account_choice"),
            admit_queued=row,
            **spawn,
        )
    except (MaxBotsExceeded, QuotaExceeded, StartsBusy, AuthSessionBusy, ServiceAuthorityUnreachable) as e:
        # Still queued only while the row is: a refusal after the row moved to ``requested`` (the
        # runtime's own quota) is that start's outcome, handled as for any start. A deciding service
        # that gives no answer at all decides nothing: the request waits for it, up to its deadline. One
        # that answers with something not to be trusted refuses the request, as it refuses a new start.
        now_row = await repo.get_meeting(row["id"])
        if now_row is not None and now_row.get("status") == admission_queue.STATUS:
            raise admission_queue.StillQueued(str(e)) from e
        raise admission_queue.LeftForAFailedStart(type(e).__name__) from e
