"""workload_redis.py — the Redis user a meeting bot connects as.

A bot talks to Redis for three things: it appends its transcript to ``transcription_segments``,
publishes live updates on ``tc:meeting:<id>:mutable`` and listens for commands on
``bot_commands:meeting:<id>``; a voice note's bot also reads its audio from
``voice_note:meeting:<id>:audio``. Each spawn defines a Redis user for exactly that — its own meeting's
two channels, the one stream, append only — and the invocation carries that user's URL instead of the
service connection meeting-api uses. No other key, channel or command is in a bot's reach; the user is
removed when the session reaches a terminal state, and any left behind is removed once it is older
than the MeetingToken it was minted beside. Redis keeps no user across a restart, so :meth:`restore`
defines again every user still in the index. A Redis that came back without its data has neither the
index nor :data:`KEPT_KEY`; then the users of the sessions the meetings table holds as running are
defined too, each kept for the usual age from that moment (a longer MeetingToken is not known there, so
such a bot loses its user at that age). The password is derived from
``BOT_REDIS_PASSWORD_SECRET`` and the session, so a live bot's credential is valid again without telling
it anything. Earlier releases derived it the same way from ``ADMIN_TOKEN``.

``REDIS_WORKLOAD_ACL=shared`` hands bots the service connection instead — a deployment's explicit
choice for a Redis that cannot define users, safe only where every person on the instance trusts
every other.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Awaitable, Callable, Iterable, Optional
from urllib.parse import quote, urlsplit, urlunsplit

#: A bot's Redis user outlives its MeetingToken by this long, then goes on the next spawn.
BOT_REDIS_USER_SLACK_S = 3600
USER_PREFIX = "vexa-bot-"
#: Hash of the users this service defined: user name → "<connection id>|<meeting id>|<epoch seconds>",
#: and "|<seconds it is kept>" when that is longer than for the others.
INDEX_KEY = "vexa:acl:bots"
#: Present while Redis keeps what this service wrote; its absence beside an absent index means Redis lost its data.
KEPT_KEY = "vexa:acl:bots:kept"
_LABEL = b"vexa-bot-redis.v1"
MODE_PER_WORKLOAD = "per-workload"
MODE_SHARED = "shared"
TRANSCRIPT_STREAM = "transcription_segments"
#: The commands a bot sends. Connection-level ones (AUTH, and CLIENT SETINFO which the client
#: tolerates being refused) need no grant.
BOT_COMMANDS = ("xadd", "publish", "subscribe", "unsubscribe", "ping", "quit")


class BotRedisError(RuntimeError):
    """The bot's Redis user could not be defined — the spawn must not proceed."""


def user_for(connection_id: str) -> str:
    return USER_PREFIX + "".join(c for c in connection_id if c.isalnum() or c == "-")


def password_for(secret: str, connection_id: str) -> str:
    if not secret:
        raise BotRedisError("BOT_REDIS_PASSWORD_SECRET is not set: a bot's Redis password cannot be derived")
    key = hmac.new(secret.encode("utf-8"), _LABEL, hashlib.sha256).digest()
    return hmac.new(key, connection_id.encode("utf-8"), hashlib.sha256).hexdigest()


def acl_rules(meeting_id: int, password: str) -> list[str]:
    """The ``ACL SETUSER`` rules for one bot session, from a clean slate."""
    mid = int(meeting_id)
    return ["reset", "on", f">{password}", f"~{TRANSCRIPT_STREAM}", "resetchannels",
            f"&tc:meeting:{mid}:mutable", f"&bot_commands:meeting:{mid}", "-@all",
            *[f"+{c}" for c in BOT_COMMANDS],
            # A voice note's audio: XREAD on this meeting's own stream, read-only, in a selector of
            # its own so the root grant (which may XADD the transcript stream) never gains a read.
            f"(%R~{voice_note_stream(mid)} +xread)"]


def voice_note_stream(meeting_id: int) -> str:
    """The Redis stream a voice note's audio frames ride, written by meeting-api, read by the bot."""
    return f"voice_note:meeting:{int(meeting_id)}:audio"


def bot_url(service_url: str, user: str, password: str) -> str:
    """``service_url`` with its credentials replaced by the bot's."""
    parts = urlsplit(service_url)
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{quote(user, safe='')}:{quote(password, safe='')}@{host}"
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


class BotRedisUsers:
    """Defines and removes bot users over meeting-api's own (async) Redis connection."""

    def __init__(self, client, service_url: str, *, secret: str, max_age_sec: float,
                 now: Optional[Callable[[], float]] = None,
                 running_sessions: Optional[Callable[[], Awaitable[Iterable[tuple[str, int]]]]] = None) -> None:
        self._r = client
        self._running_sessions = running_sessions
        self._url = service_url
        self._secret = secret
        self._run_id: Optional[str] = None
        self._max_age = max_age_sec
        self._now = now or time.time

    async def grant(self, connection_id: str, meeting_id: int, token_sec: float = 0) -> str:
        """Define the session's bot user and return the URL its bot connects with. Users older than
        ``max_age_sec`` are removed on the way; one whose MeetingToken lives longer (``token_sec``) is kept
        until ``BOT_REDIS_USER_SLACK_S`` after it. Raises :class:`BotRedisError`."""
        user = user_for(connection_id)
        keep = token_sec + BOT_REDIS_USER_SLACK_S if token_sec else 0
        longer = f"|{int(keep)}" if keep > self._max_age else ""
        try:
            password = password_for(self._secret, connection_id)
            await self._expire_stale()
            await self._r.execute_command("ACL", "SETUSER", user, *acl_rules(meeting_id, password))
            await self._r.hset(INDEX_KEY, user, f"{connection_id}|{int(meeting_id)}|{int(self._now())}{longer}")
            await self._r.set(KEPT_KEY, "1")
        except Exception as e:  # noqa: BLE001 — any failure leaves the bot without a credential
            raise BotRedisError(f"the bot's Redis user could not be defined: {type(e).__name__}") from e
        return bot_url(self._url, user, password)

    async def revoke(self, connection_id: str) -> None:
        """Remove the session's bot user. Best-effort: the age sweep removes what this misses."""
        user = user_for(connection_id)
        await self._r.execute_command("ACL", "DELUSER", user)
        await self._r.hdel(INDEX_KEY, user)

    async def restore(self) -> int:
        """Define again every user Redis no longer has (it keeps none across a restart): those in the
        index; and, when Redis lost its data, those of the running sessions, indexed again from now.
        Returns how many were restored."""
        index = await self._index()
        sessions = {user: (connection_id, meeting_id)
                    for user, (connection_id, meeting_id, _granted, _keep) in index.items()}
        restored = await self._define_missing(sessions)
        if self._running_sessions is not None and not index and not await self._r.exists(KEPT_KEY):
            restored += await self._restore_running()
        await self._r.set(KEPT_KEY, "1")
        return restored

    async def _restore_running(self) -> int:
        """The users of the running sessions, from the meetings table. A session that ended while they
        were defined loses its user again, so no ended session keeps one."""
        running = {user_for(c): (c, int(m)) for c, m in await self._running_sessions()}
        for user, (connection_id, meeting_id) in running.items():
            await self._r.hset(INDEX_KEY, user, f"{connection_id}|{meeting_id}|{int(self._now())}")
        defined = await self._define_missing(running)
        still = {user_for(c) for c, _m in await self._running_sessions()}
        for user, (connection_id, _meeting_id) in running.items():
            if user not in still:
                await self.revoke(connection_id)
        return defined

    async def _define_missing(self, sessions: dict[str, tuple[str, int]]) -> int:
        defined = 0
        for user, (connection_id, meeting_id) in sessions.items():
            if await self._r.execute_command("ACL", "GETUSER", user):
                continue
            await self._r.execute_command(
                "ACL", "SETUSER", user, *acl_rules(meeting_id, password_for(self._secret, connection_id)))
            defined += 1
        return defined

    async def restore_if_restarted(self) -> int:
        """:meth:`restore` the moment Redis is a new process (its ``run_id`` changed) — a live bot's
        subscription is down until its user exists again, so this runs on a short tick and costs one
        ``INFO`` when nothing happened."""
        info = await self._r.info("server")
        run_id = (info or {}).get("run_id")
        if run_id == self._run_id:
            return 0
        restored = await self.restore()
        self._run_id = run_id
        return restored

    async def _index(self) -> dict[str, tuple[str, int, float, float]]:
        out: dict[str, tuple[str, int, float, float]] = {}
        for user, value in (await self._r.hgetall(INDEX_KEY) or {}).items():
            user = user.decode() if isinstance(user, bytes) else user
            value = value.decode() if isinstance(value, bytes) else str(value)
            parts = value.split("|")
            try:
                out[user] = (parts[0], int(parts[1]), float(parts[2]), float(parts[3]) if len(parts) > 3 else 0.0)
            except (IndexError, ValueError):
                out[user] = (parts[0], 0, 0.0, 0.0)
        return out

    async def _expire_stale(self) -> None:
        current = self._now()
        for user, (_conn, _mid, granted, keep) in (await self._index()).items():
            if current - granted > max(self._max_age, keep):
                await self._r.execute_command("ACL", "DELUSER", user)
                await self._r.hdel(INDEX_KEY, user)
