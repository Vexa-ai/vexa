"""Build the bot's invocation (BOT_CONFIG) + the runtime workload spec, conforming to the sealed
``invocation.v1`` + ``runtime.v1`` contracts (validated AT THE SEAM, P8 — loaded by path).

The parent ``meetings.request_bot`` assembled a ``BOT_CONFIG`` dict, minted a stateless
``MeetingToken`` (HS256 JWT) into it, and POSTed a spawn request to the runtime API. This carve
ports the CORE of that:

  * ``mint_meeting_token(...)`` — re-exported from ``meeting_token``: the session-bound HS256
    MeetingToken the bot carries; the lifecycle callback and the uploads admit it for that session.
  * ``build_invocation(...)`` — the parent's ``BOT_CONFIG`` as an ``invocation.v1`` ``Invocation``
    (camelCase fields, ``None`` stripped). Validated against the sealed schema before it ships.
  * ``build_workload_spec(...)`` — wrap the invocation as the ONE env var the bot reads
    (``BOT_CONFIG``) inside a ``runtime.v1`` ``WorkloadSpec``. ``profile`` is derived from the
    invocation's ``platform`` (``PLATFORM_PROFILES`` below) — ``"meeting-bot"`` for every browser
    platform, ``"discord-bot"`` for discord. Validated against the sealed schema.

continue_meeting / max-bots / join-retry are P3 — NOT here; ``request_bot`` leaves the seam.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

import jsonschema
from referencing import Registry, Resource

from ..meeting_token import mint_meeting_token  # noqa: F401 — re-exported for the spawn flow

# ── sealed-schema loaders (the seam, P8 — by path, not import) ──────────────────────────────────


def _load_schema(rel: Path) -> dict:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / rel
        if candidate.is_file():
            return json.loads(candidate.read_text())
    raise FileNotFoundError(f"sealed contract not found by path: {rel}")


_INVOCATION_SCHEMA = _load_schema(
    Path("meetings") / "contracts" / "invocation.v1" / "invocation.schema.json"
)
_RUNTIME_SCHEMA = _load_schema(
    Path("runtime") / "contracts" / "runtime.v1" / "runtime.schema.json"
)
_INV_REGISTRY = Registry().with_resource(
    _INVOCATION_SCHEMA["$id"], Resource.from_contents(_INVOCATION_SCHEMA)
)

#: The platforms the MEETING-BOT spawn flow can actually invoke — the sealed invocation.v1
#: Platform enum, read from the schema itself so this set can never drift from what
#: ``build_invocation`` will accept. NB: api.v1's Platform enum is WIDER (it also seals
#: ``browser_session``, whose runtime path is a distinct non-meeting workload — #816); the
#: router refuses the difference with a typed 422 BEFORE any DB write, instead of writing a
#: meeting row and then dying inside the schema validation with a 500 that orphans the row.
SPAWNABLE_PLATFORMS = frozenset(_INVOCATION_SCHEMA["$defs"]["Platform"]["enum"])
_RT_REGISTRY = Registry().with_resource(
    _RUNTIME_SCHEMA["$id"], Resource.from_contents(_RUNTIME_SCHEMA)
)

# Platforms with NO meeting URL at all — a Discord voice channel has no join-by-URL concept: the
# bot is OAuth2-invited to the guild once, then joins a channel by its snowflake id over the
# gateway (``native_meeting_id`` alone is sufficient and authoritative);
# ``https://discord.com/channels/{guild}/{channel}`` is a human deep link the bot never parses
# (#875 A1). Lives here (not service.py, which imports FROM this module) and is re-exported from
# ``service`` for callers that already do ``from .service import NO_MEETING_URL_PLATFORMS``
# (router.py's URL-required gate).
NO_MEETING_URL_PLATFORMS = frozenset({"discord"})

# Platform → runtime profile (core/runtime/src/runtime_kernel/profiles.py's ProfileRegistry keys).
# Every platform not listed here resolves to the shared "meeting-bot" Playwright browser profile —
# only a platform that ships its OWN runtime image (discord's DAVE receive service, not a browser)
# needs an entry. THE single place this mapping lives: runtime.v1 keeps ``profile`` opaque to the
# kernel (it just resolves whatever name arrives in the spec), so platform-awareness belongs here,
# on the meeting-api side, not in the kernel.
PLATFORM_PROFILES = {"discord": "discord-bot"}
_DEFAULT_PROFILE = "meeting-bot"


def profile_for_platform(platform: str) -> str:
    """The ``runtime.v1`` profile a ``platform``'s bot spawns under (``PLATFORM_PROFILES``, default
    ``"meeting-bot"``)."""
    return PLATFORM_PROFILES.get(platform, _DEFAULT_PROFILE)


def _conforms(obj: dict, schema: dict, registry: Registry, shape: str) -> None:
    jsonschema.Draft202012Validator(
        {"$ref": f"{schema['$id']}#/$defs/{shape}"}, registry=registry
    ).validate(obj)


def conforms_invocation(obj: dict) -> None:
    """Validate ``obj`` against ``invocation.v1#/$defs/Invocation`` (raises on non-conformance)."""
    _conforms(obj, _INVOCATION_SCHEMA, _INV_REGISTRY, "Invocation")


def conforms_workload_spec(obj: dict) -> None:
    """Validate ``obj`` against ``runtime.v1#/$defs/WorkloadSpec`` (raises on non-conformance)."""
    _conforms(obj, _RUNTIME_SCHEMA, _RT_REGISTRY, "WorkloadSpec")


# The MeetingToken is minted by ``meeting_token.mint_meeting_token`` (re-exported here for the
# spawn flow and the bot_spawn front door).


# ── invocation + workload-spec builders ─────────────────────────────────────────────────────────


def build_invocation(
    *,
    meeting_id: int,
    platform: str,
    meeting_url: Optional[str],
    bot_name: str,
    passcode: Optional[str] = None,
    token: str,
    native_meeting_id: Optional[str],
    connection_id: str,
    language: Optional[str] = None,
    allowed_languages: Optional[list[str]] = None,
    task: Optional[str] = None,
    transcription_tier: str = "realtime",
    redis_url: str,
    automatic_leave: Optional[dict] = None,
    meeting_api_callback_url: Optional[str] = None,
    transcribe_enabled: bool = True,
    recording_enabled: bool = False,
    capture_modes: Optional[list[str]] = None,
    capture_signal_enabled: Optional[bool] = None,
    recording_upload_url: Optional[str] = None,
    transcription_service_url: Optional[str] = None,
    transcription_service_token: Optional[str] = None,
    transcription_model: Optional[str] = None,
    transcription_service_owner: Optional[str] = None,
    authenticated: Optional[bool] = None,
    userdata_s3_path: Optional[str] = None,
    s3_endpoint: Optional[str] = None,
    s3_bucket: Optional[str] = None,
    s3_access_key: Optional[str] = None,
    s3_secret_key: Optional[str] = None,
    session_writeback_url: Optional[str] = None,
    voice_note: Optional[dict] = None,
    call: Optional[dict] = None,
    session_restore_url: Optional[str] = None,
    meeting_host_allow: Optional[list[str]] = None,
    chat_notice: Optional[str] = None,
    chat_stop_words: Optional[list[str]] = None,
) -> dict:
    """Assemble the bot's ``invocation.v1`` Invocation (the parent's ``BOT_CONFIG``).

    ``None`` values are stripped (the parent strips them before serializing). The result is
    validated against the sealed schema — a malformed invocation never ships.

    ``session_writeback_url`` rides only beside ``authenticated``: it is where the bot PUTs its
    session-profile.v1 write-back, and a bot older than v0.13.2 refuses an invocation carrying it.
    ``session_restore_url`` likewise: where a bot joining as a saved bot account GETs its profile.
    """
    if session_writeback_url is not None and not authenticated:
        raise ValueError("sessionWritebackUrl is sent only in authenticated mode")
    if session_restore_url is not None and not authenticated:
        raise ValueError("sessionRestoreUrl is sent only in authenticated mode")
    invocation: dict[str, Any] = {
        "platform": platform,
        "meetingUrl": meeting_url,
        "botName": bot_name,
        "passcode": passcode,
        "nativeMeetingId": native_meeting_id,
        "token": token,
        "connectionId": connection_id,
        "meeting_id": meeting_id,
        "redisUrl": redis_url,
        "language": language,
        # transcription-language.v1's list (restricted detection). Empty is the same as absent, so
        # it is stripped with the Nones and an auto or forced bot carries no list at all.
        "allowedLanguages": list(allowed_languages) if allowed_languages else None,
        "task": task,
        "transcriptionTier": transcription_tier,
        "transcribeEnabled": transcribe_enabled,
        "transcriptionServiceUrl": transcription_service_url,
        "transcriptionServiceToken": transcription_service_token,
        "transcriptionModel": transcription_model,
        # `customer` only: the bot then holds every request to the endpoint to its outbound URL
        # guard. The deployment's own endpoint is left unstated (an older bot refuses the field).
        "transcriptionServiceOwner": "customer" if transcription_service_owner == "customer" else None,
        "recordingEnabled": recording_enabled,
        "captureModes": capture_modes,
        # O-TEL-1 (sealed invocation.v1 field): tee the raw captured-signal.v1 stream to durable
        # storage for offline replay. Orthogonal to recordingEnabled — the transcript and recording
        # paths are unaffected either way. None is STRIPPED below, which leaves the bot on its own
        # VEXA_CAPTURE_SIGNAL env default (the local hot-loop path); the spawn path always passes an
        # explicit boolean so a prod bot never has to guess.
        "captureSignalEnabled": capture_signal_enabled,
        "recordingUploadUrl": recording_upload_url,
        "meetingApiCallbackUrl": meeting_api_callback_url,
        "automaticLeave": automatic_leave,
        # Authenticated-bot mode (sealed invocation.v1 auth block): the bot restores the stored
        # browser session from the userdata store before launch and joins signed-in. Deployment-
        # scoped — set by the BOT_AUTHENTICATED knob in ``request_bot``; None-stripped otherwise
        # so anonymous invocations carry no auth fields at all.
        "authenticated": authenticated,
        "userdataS3Path": userdata_s3_path,
        "s3Endpoint": s3_endpoint,
        "s3Bucket": s3_bucket,
        "s3AccessKey": s3_access_key,
        "s3SecretKey": s3_secret_key,
        # The authenticated bot's session write-back sink (session-profile.v1's route, this session's
        # uid in the path). The bot reads it from here and derives no URL from the others.
        "sessionWritebackUrl": session_writeback_url,
        # A voice note (#1783): the note's audio stream and limits; present exactly when the platform
        # is voice_note (the schema requires it there and refuses it anywhere else).
        "voiceNote": voice_note,
        # A call (#1783): the LiveKit room the listener joins hidden, with its own token; present
        # exactly when the platform is vexa_call.
        "call": call,
        # A bot-account bot's restore source (session-profile.v1's GET route, this session's uid in
        # the path): it restores its profile from here instead of the userdata store.
        "sessionRestoreUrl": session_restore_url,
        # The operator's meeting-host allowance (VEXA_MEETING_HOST_ALLOW entries): internal hosts
        # and networks the bot's navigation guard admits. Absent: every navigation must reach a
        # public address.
        "meetingHostAllow": list(meeting_host_allow) if meeting_host_allow else None,
        # Chat consent (the bot's chat-consent.ts): the notice posted on admission and the whole chat
        # lines that make the bot leave. Sent only when the caller set them (an older bot refuses the
        # fields).
        "chatNotice": chat_notice or None,
        "chatStopWords": list(chat_stop_words) if chat_stop_words else None,
    }
    # `meetingUrl` is required and nullable: a voice note has nothing to join and says so with null,
    # and neither has a discord voice channel (NO_MEETING_URL_PLATFORMS).
    invocation = {k: v for k, v in invocation.items() if v is not None or k == "meetingUrl"}
    conforms_invocation(invocation)
    return invocation


SIGNED_IN_PROFILE_ENV = "VEXA_SIGNED_IN_BOT_PROFILE"


def bot_profile(*, signed_in: bool, env: Optional[dict] = None) -> str:
    """The runtime profile a bot runs as: ``meeting-bot``, or, for a bot signed in as a bot account (and
    a browser session), the profile ``VEXA_SIGNED_IN_BOT_PROFILE`` names (the runtime's
    ``meeting-bot-signed-in``, its own image). Unset: every bot is ``meeting-bot``, as before."""
    env = os.environ if env is None else env
    named = (env.get(SIGNED_IN_PROFILE_ENV) or "").strip()
    return named if (signed_in and named) else "meeting-bot"


#: Set to ``true``: a bot's workload spec names its platform as its ``resourceClass``, so the runtime sizes it by
#: platform where the deployment does (``RUNTIME_BOT_CPU_<PLATFORM>`` …). Unset: the spec is as before, which an
#: older runtime requires (its WorkloadSpec refuses a field it does not know).
RESOURCES_BY_PLATFORM_ENV = "VEXA_BOT_RESOURCES_BY_PLATFORM"

#: The id of the one user whose bots are test-room bots: their workload spec names ``test_room_<platform>`` as its
#: ``resourceClass``, so the runtime sizes and places them by its ``test_room_*`` settings and no other bot's. Independent
#: of ``VEXA_BOT_RESOURCES_BY_PLATFORM``. Unset: no bot is a test-room bot.
TEST_ROOM_USER_ENV = "VEXA_TEST_ROOM_USER_ID"
TEST_ROOM_CLASS_PREFIX = "test_room_"


def resource_class(platform: Optional[str], user_id: Optional[object] = None,
                   env: Optional[dict] = None) -> Optional[str]:
    """The ``resourceClass`` a bot's workload spec names, or ``None`` for none (the spec as before)."""
    env = os.environ if env is None else env
    if not platform:
        return None
    test_room_user = (env.get(TEST_ROOM_USER_ENV) or "").strip()
    if test_room_user and user_id is not None and str(user_id).strip() == test_room_user:
        return TEST_ROOM_CLASS_PREFIX + platform
    if (env.get(RESOURCES_BY_PLATFORM_ENV) or "").strip().lower() in ("1", "true"):
        return platform
    return None


def build_workload_spec(
    *,
    workload_id: str,
    invocation: dict,
    callback_url: Optional[str] = None,
    extra_env: Optional[dict[str, str]] = None,
    avoid_nodes: Optional[list[str]] = None,
    user_id: Optional[object] = None,
) -> dict:
    """Wrap ``invocation`` as the bot's ONE config env var (``VEXA_BOT_CONFIG``) inside a ``runtime.v1``
    ``WorkloadSpec``. ``profile`` is resolved from ``invocation["platform"]`` via
    ``profile_for_platform`` — ``"meeting-bot"`` for every browser platform, ``"discord-bot"`` for
    discord (PLATFORM_PROFILES, the one place this mapping lives). The bot IMAGE resolves from the
    kernel's profile registry from THAT name — NOT carried in the spec; runtime.v1 keeps ``profile``
    opaque to the kernel (P11), so platform-awareness stays here, on the meeting-api side. Validated
    against the sealed schema.

    The sealed ``invocation.v1`` contract (ADR-0002) names this env var ``VEXA_BOT_CONFIG`` — what the
    carved v0.12 bot (``config.ts``) and the runtime profile read. We ALSO emit the legacy ``BOT_CONFIG``
    alias so the 0.11-derived published image (``vexaai/vexa-bot:dev``) still boots; ``VEXA_BOT_CONFIG``
    is authoritative. (The mock-bot L3 lane surfaced this: the carved bot got no config under ``BOT_CONFIG``.)"""
    payload = json.dumps(invocation, separators=(",", ":"))
    env: dict[str, str] = {"VEXA_BOT_CONFIG": payload, "BOT_CONFIG": payload}
    if extra_env:
        env.update({k: str(v) for k, v in extra_env.items()})
    spec: dict[str, Any] = {
        "workloadId": workload_id,
        "profile": PLATFORM_PROFILES.get(invocation["platform"])
        or bot_profile(signed_in=bool(invocation.get("authenticated"))),
        "env": env,
    }
    if callback_url:
        spec["callbackUrl"] = callback_url
    # The launching user's id decides only the test-room class (resource_class); it never reaches the spec otherwise.
    klass = resource_class(invocation.get("platform"), user_id)
    if klass:
        spec["resourceClass"] = klass
    # Nodes a refused earlier attempt ran on (lifecycle/meet_respawn.py): the runtime prefers others,
    # never requires it. Sent only on a respawn, so a first spawn's spec is unchanged.
    if avoid_nodes:
        spec["avoidNodes"] = list(dict.fromkeys(avoid_nodes))[-10:]
    conforms_workload_spec(spec)
    return spec
