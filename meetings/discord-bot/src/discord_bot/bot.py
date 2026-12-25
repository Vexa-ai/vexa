"""Composition root.

Boots from ``VEXA_BOT_CONFIG``, joins the Discord voice channel named by the invocation's
``nativeMeetingId`` (no slash commands: like every other meeting-bot kind, this container is
spawned already knowing which meeting to join), receives per-speaker audio over the DAVE/E2EE
voice-gateway path, and reports through lifecycle.v1 / transcript.v1 / acts.v1.

Wires the real py-cord client, ``DAVEVoiceClient``, redis, and httpx into a ``MeetingSession`` (the
tested orchestration core, ``session.py``). Most of this module is NOT part of the offline test
suite, since it needs a live Discord gateway connection and a real Discord Application bot token,
which cannot be faked meaningfully offline; ``session.py`` carries the logic this module drives,
unit tested there with fakes. The two exceptions are ``_on_connect_task_done`` and the login-failure
lifecycle-emit path, both plain asyncio/dict logic with no discord.py dependency, unit tested in
``tests/test_bot.py``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
from typing import Any, Callable, Optional

import discord
import httpx
import redis.asyncio as redis_asyncio

from discord_bot.adapters.acts_redis import ActsSource, RedisPubSubClient
from discord_bot.adapters.lifecycle_http import LifecycleSink
from discord_bot.adapters.transcribe_http import transcribe as transcribe_http
from discord_bot.adapters.transcript_redis import TranscriptSink
from discord_bot.dave_voice.discord_protocol import DAVEVoiceProtocol
from discord_bot.dave_voice.voice_client import DAVEVoiceClient
from discord_bot.invocation import InvocationError, load_invocation
from discord_bot.session import MeetingSession, failed_event

# libdave (via dave.py) logs per-frame decrypt failures through the "dave" logger. A chunk of
# frames legitimately fail at stream start / silence / epoch edges — the successful frames are
# plenty for accurate transcripts, so silence the noise (bot.py precedent).
logging.getLogger("dave").setLevel(logging.CRITICAL)

FLUSH_POLL_S = 0.2  # matches the bridge's flusher tick
ALONE_POLL_S = 5.0  # channel-roster poll for leave-on-empty-channel
VOICE_START_S = 30.0  # the voice handshake, end to end
#: How long one request to the speech service may wait, unless BOT_STT_TIMEOUT_SEC says otherwise (at least 20 s),
#: as for the browser bot.
STT_TIMEOUT_S = 90.0
MIN_STT_TIMEOUT_S = 20.0
#: How long a stopping bot waits for its last utterances to be transcribed, as the browser bot's. meeting-api
#: deletes a stopping bot after its stop grace (45 s by default); the rest is left for the end to be reported.
STOP_TRANSCRIBE_BUDGET_S = 25.0
#: The hard end of a session, as the browser bot's (BOT_MAX_ACTIVE_MS, default 4 h).
DEFAULT_MAX_ACTIVE_MS = 4 * 60 * 60 * 1000
#: Discord closes the voice socket with it when the bot is disconnected from the channel by a person,
#: moved, or the channel is deleted.
DISCONNECTED_FROM_CHANNEL = 4014
#: TCP keepalive on the Redis connection (idle, interval, count): a link that dies without a word, as when Redis's
#: node is lost, ends in an error after about 25 s, and the command listener then listens again.
REDIS_KEEPALIVE = {opt: value for name, value in (("TCP_KEEPIDLE", 10), ("TCP_KEEPINTVL", 5), ("TCP_KEEPCNT", 3))
                   if (opt := getattr(socket, name, None)) is not None}


def _log(message: str) -> None:
    print(f"[discord-bot] {message}", flush=True)


async def _http_post(url: str, headers: dict, body: str) -> tuple[bool, int]:
    async with httpx.AsyncClient() as client:
        res = await client.post(url, headers=headers, content=body, timeout=10.0)
        return res.is_success, res.status_code


async def _name_for(guild: discord.Guild, cache: dict[int, str], user_id: int) -> str:
    if user_id in cache:
        return cache[user_id]
    member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except Exception:  # noqa: BLE001 — a lookup failure falls back to the raw id, never fatal
            member = None
    name = member.display_name if member else str(user_id)
    cache[user_id] = name
    return name


def _redis_client(url: str) -> redis_asyncio.Redis:
    return redis_asyncio.from_url(url, socket_keepalive=True, socket_keepalive_options=REDIS_KEEPALIVE)


def _non_bot_member_count(channel: discord.VoiceChannel, own_id: int) -> int:
    # NOT channel.members: that property reads the guild member cache, which is only populated
    # under the privileged members intent this bot deliberately does not request. Without it the
    # cache reads empty, the count is 0 from the moment we join, and left_alone fires with humans
    # mid-conversation (live witness, 2026-08-14). channel.voice_states is the py-cord-documented
    # replacement "when the member cache is unavailable": Discord pushes a voice state for every
    # occupant regardless of intents. Count everyone but ourselves; when a Member object IS cached
    # we still use it to exclude other bots (an uncached occupant counts as human, the safe
    # default: overcounting keeps the bot in the call, undercounting is the bug this replaces).
    count = 0
    for uid in channel.voice_states:
        if uid == own_id:
            continue
        member = channel.guild.get_member(uid)
        if member is not None and member.bot:
            continue
        count += 1
    return count


def _on_connect_task_done(task: asyncio.Task[None], *, stop_event: asyncio.Event, log: Callable[[str], None] = _log) -> None:
    """``connect_task`` done-callback: if the gateway task drops or ``client.connect()`` raises
    after join, the coroutine would otherwise die silently and ``run()`` would wait on
    ``stop_event`` forever. Set it here so a dead gateway always unblocks shutdown."""
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        log(f"gateway connect task ended with an exception: {exc!r}")
    stop_event.set()


async def run(env: Optional[dict[str, str]] = None) -> int:
    """Boot, join, run until stopped, report. Returns the process exit code."""
    env = os.environ if env is None else env
    try:
        inv = load_invocation(env)
    except InvocationError as e:
        _log(f"FATAL {e}")
        return 1

    lifecycle = LifecycleSink(inv.get("meetingApiCallbackUrl") or "", token=inv.get("token"), post=_http_post, log=_log)

    async def refuse(fault: str, *, reason: str, completion_reason: str) -> int:
        """Log the fault for the operator; report a reason the meeting's owner can read."""
        _log(f"FATAL {fault}")
        await lifecycle.emit(failed_event(inv.get("connectionId") or "", failure_stage="requested",
                                          completion_reason=completion_reason, reason=reason))
        return 1

    discord_token = env.get("DISCORD_TOKEN")
    if not discord_token:
        return await refuse("DISCORD_TOKEN is not set (forwarded by the discord-bot runtime profile)",
                            reason="this deployment has no Discord bot token", completion_reason="join_failure")
    native_meeting_id = inv.get("nativeMeetingId")
    if not native_meeting_id:
        return await refuse("invocation.v1: nativeMeetingId is required (the Discord voice channel id)",
                            reason="the meeting names no Discord voice channel", completion_reason="validation_error")

    redis_client = _redis_client(inv["redisUrl"])
    meeting_id = inv.get("meeting_id") or native_meeting_id or inv.get("connectionId") or "session"
    transcript = TranscriptSink(redis_client, meeting_id, native_meeting_id=native_meeting_id,
                                token=inv.get("token"))

    transcription_url = inv.get("transcriptionServiceUrl") if inv.get("transcribeEnabled", True) else None
    stt_client = httpx.AsyncClient()
    transcription_token = inv.get("transcriptionServiceToken")
    stt_timeout_s = _stt_timeout_s(env)

    async def transcribe_fn(wav: bytes, language: Optional[str]) -> Optional[str]:
        if not transcription_url:
            return None
        return await transcribe_http(
            wav, url=transcription_url, token=transcription_token, language=language,
            model=inv.get("transcriptionModel"), public_only=inv.get("transcriptionServiceOwner") == "customer",
            client=stt_client, timeout=stt_timeout_s, log=_log,
        )

    name_cache: dict[int, str] = {}

    intents = discord.Intents.default()
    intents.voice_states = True
    client = discord.Client(intents=intents)

    session: Optional[MeetingSession] = None
    voice_protocol: Optional[DAVEVoiceProtocol] = None
    dave_client: Optional[DAVEVoiceClient] = None
    acts_client: Optional[RedisPubSubClient] = None
    background_tasks: list[asyncio.Task[None]] = []
    stop_event = asyncio.Event()
    joined = asyncio.Event()

    @client.event
    async def on_ready() -> None:
        nonlocal session, voice_protocol, dave_client, acts_client
        if session is not None:
            return  # the gateway reconnected; the voice session goes on
        session = MeetingSession(
            invocation=inv, lifecycle=lifecycle, transcript=transcript,
            transcribe=transcribe_fn, name_for=lambda uid: _name_for(channel.guild, name_cache, uid),
        )
        session.on_stop_requested(lambda: stop_event.set())
        await session.emit_joining()

        if not discord.opus.is_loaded():
            for lib in ("libopus.so.0", "libopus.so", "opus"):
                try:
                    discord.opus.load_opus(lib)
                    break
                except Exception:  # noqa: BLE001 — try the next candidate name
                    continue

        try:
            channel = await client.fetch_channel(int(native_meeting_id))
            if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                raise ValueError("the channel is not a voice channel")
        except Exception as e:  # noqa: BLE001
            await session.emit_failed(failure_stage="joining", completion_reason="join_failure", reason=str(e))
            stop_event.set()
            return

        try:
            voice_protocol = await channel.connect(cls=DAVEVoiceProtocol, timeout=20)
        except Exception as e:  # noqa: BLE001
            await session.emit_failed(failure_stage="joining", completion_reason="join_failure", reason=str(e))
            stop_event.set()
            return
        if not (voice_protocol.token and voice_protocol.endpoint and voice_protocol.session_id):
            await voice_protocol.disconnect(force=True)
            await session.emit_failed(
                failure_stage="joining", completion_reason="join_failure",
                reason="incomplete voice handshake credentials",
            )
            stop_event.set()
            return

        dave_client = DAVEVoiceClient(
            server_id=channel.guild.id, channel_id=channel.id, user_id=client.user.id,
            session_id=voice_protocol.session_id, token=voice_protocol.token, endpoint=voice_protocol.endpoint,
            on_pcm=session.on_pcm, on_closed=lambda code: _on_voice_closed(session, code),
        )
        try:
            await asyncio.wait_for(dave_client.start(), VOICE_START_S)
        except Exception as e:  # noqa: BLE001
            await voice_protocol.disconnect(force=True)
            await session.emit_failed(failure_stage="joining", completion_reason="join_failure",
                                      reason=str(e) or type(e).__name__)
            stop_event.set()
            return

        acts_client = RedisPubSubClient(redis_client)  # hoisted: _teardown must close its listener
        acts = ActsSource(acts_client, meeting_id, log=_log)
        await acts.subscribe(session.handle_act)

        await session.emit_active()
        joined.set()
        background_tasks.append(asyncio.create_task(_max_active(session, _max_active_s(env))))
        background_tasks.append(asyncio.create_task(_flush_loop(session, stop_event)))
        background_tasks.append(
            asyncio.create_task(_alone_loop(session, channel, client.user.id if client.user else 0, stop_event))
        )

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass  # signal handlers are POSIX-only; the runtime kernel's stop still lands via acts.v1 leave

    try:
        await client.login(discord_token)
    except Exception as e:  # noqa: BLE001 (no MeetingSession yet, so emit failed directly; unlike every
        # join-failure branch above, which calls session.emit_failed once session exists)
        await lifecycle.emit(
            failed_event(
                inv.get("connectionId") or "", failure_stage="requested", completion_reason="join_failure",
                reason=str(e),
            )
        )
        await stt_client.aclose()
        await redis_client.aclose()
        return 1
    connect_task = asyncio.create_task(client.connect())
    connect_task.add_done_callback(lambda t: _on_connect_task_done(t, stop_event=stop_event, log=_log))
    await stop_event.wait()
    if session is not None and joined.is_set() and connect_task.done():
        session.fail("the Discord gateway connection was lost")

    await _teardown(
        # A join that failed is no session: "completed" after it would be a second end.
        session=session if joined.is_set() else None,
        dave_client=dave_client,
        voice_protocol=voice_protocol,
        client=client,
        connect_task=connect_task,
        background_tasks=background_tasks,
        acts_client=acts_client,
        redis_client=redis_client,
    )
    await stt_client.aclose()
    if session is None or not session.ended:  # Discord dropped the login before the bot was in the room
        await lifecycle.emit(failed_event(inv.get("connectionId") or "", failure_stage="requested",
                                          completion_reason="join_failure",
                                          reason="the Discord gateway closed before the bot had joined"))
    return 0 if joined.is_set() and session.failure is None else 1


def _stt_timeout_s(env: Any) -> float:
    raw = (env.get("BOT_STT_TIMEOUT_SEC") or "").strip()
    if not raw:
        return STT_TIMEOUT_S
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 0.0
    if not seconds >= MIN_STT_TIMEOUT_S:
        _log(f"BOT_STT_TIMEOUT_SEC={raw!r} is invalid (must be a number of seconds >= 20); using {STT_TIMEOUT_S:g} s")
        return STT_TIMEOUT_S
    return seconds


def _max_active_s(env: Any) -> float:
    try:
        ms = float(env.get("BOT_MAX_ACTIVE_MS") or 0)
    except ValueError:
        ms = 0
    return (ms if ms > 0 else DEFAULT_MAX_ACTIVE_MS) / 1000


async def _max_active(session: MeetingSession, seconds: float) -> None:
    await asyncio.sleep(seconds)
    session.request_stop("max_bot_time_exceeded")


def _on_voice_closed(session: MeetingSession, code: Optional[int]) -> None:
    """The voice socket is gone and with it all audio: end the session rather than sit deaf in the room."""
    if code == DISCONNECTED_FROM_CHANNEL:
        session.request_stop("evicted")
    else:
        session.fail(f"the Discord voice connection closed ({code})")


async def _best_effort(step: str, coro: "Any", log: Callable[[str], None] = _log) -> None:
    """Await one teardown step, logging instead of raising. Teardown must ALWAYS reach the redis
    close at the end: the most likely trigger for teardown is a dead gateway (routed here by
    _on_connect_task_done), which is exactly when voice_protocol.disconnect() or client.close()
    can raise. A raise mid-teardown skipping the remaining cleanup is the same bug class this
    function chain exists to fix."""
    try:
        await coro
    except Exception as e:  # noqa: BLE001 (teardown: report and continue, never abort cleanup)
        log(f"teardown: {step} failed: {e!r}")


async def _teardown(
    *,
    session: Optional[MeetingSession],
    dave_client: Optional[DAVEVoiceClient],
    voice_protocol: Optional[DAVEVoiceProtocol],
    client: Any,
    connect_task: Optional["asyncio.Task[Any]"],
    background_tasks: list["asyncio.Task[None]"],
    acts_client: Optional[Any],
    redis_client: Any,
) -> None:
    """Ordered, raise-proof shutdown. The order is load-bearing, in three ways:

    1. Stop the DAVE receive pipeline BEFORE the final drain: PCM keeps arriving via on_pcm until
       dave_client.stop() returns, so draining first leaves a window whose audio is never flushed.
    2. flush_all() then emit_completed(): the final lifecycle event must postdate the last segment. The
       flush gets STOP_TRANSCRIBE_BUDGET_S at most, so a stalled speech service cannot hold back the end, and the
       poll loops end before the end is reported, so a tick the budget cut short publishes nothing after it.
    3. Every redis USER dies before redis closes: the flush/alone poll loops AND the acts.v1
       pubsub listener (RedisPubSubClient's _listen task; missing it left the identical
       ConnectionError in the post-fix live-witness log). Each step is best-effort so a raising
       step cannot skip the ones after it; the redis close itself is the last word.
    """
    if dave_client is not None:
        await _best_effort("dave_client.stop", dave_client.stop())
    if session is not None:
        await _best_effort("flush_all", asyncio.wait_for(session.flush_all(), STOP_TRANSCRIBE_BUDGET_S))
    for task in background_tasks:
        task.cancel()
    if background_tasks:
        await asyncio.gather(*background_tasks, return_exceptions=True)
    if session is not None:
        if session.failure is not None:
            await _best_effort("emit_failed", session.emit_failed(failure_stage="active", reason=session.failure))
        else:
            await _best_effort("emit_completed", session.emit_completed(session.stop_reason or "stopped"))
    if voice_protocol is not None:
        await _best_effort("voice disconnect", voice_protocol.disconnect(force=True))
    await _best_effort("client.close", client.close())
    if connect_task is not None:
        connect_task.cancel()
    if acts_client is not None:
        await _best_effort("acts listener close", acts_client.close())
    await _best_effort("redis close", redis_client.aclose())


async def _flush_loop(session: MeetingSession, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=FLUSH_POLL_S)
        except asyncio.TimeoutError:
            pass
        if stop_event.is_set():
            return  # the final flush in _teardown takes what is left
        await session.flush_ready()


async def _alone_loop(
    session: MeetingSession, channel: discord.VoiceChannel, own_id: int, stop_event: asyncio.Event
) -> None:
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=ALONE_POLL_S)
        except asyncio.TimeoutError:
            pass
        if stop_event.is_set():
            return
        if session.observe_channel_members(_non_bot_member_count(channel, own_id)):
            session.request_stop(session.alone_reason)
