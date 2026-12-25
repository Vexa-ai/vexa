"""Profile → Runnable registry. A `profile` is opaque in runtime.v1; the Runtime resolves it to
HOW to run it — an `image` (container backends) and/or a `command` (process backend / container
override). The contract never sees this; it's Runtime config (policy), per deployment.

This is the REAL registry (it replaces the old `test-sleep` stub). It resolves the workload kinds
the control plane spawns, derived from 0.11's `profiles.yaml`:

  • meeting-bot — image `${BROWSER_IMAGE}`, the bot's constructor delivered as one env var
                 `VEXA_BOT_CONFIG` (invocation.v1).
  • nextcloud-talk-bot — the meeting bot plus the deployment's Nextcloud login, locked against the spec.
  • discord-bot — the Discord bot, a Python service under `${DISCORD_BOT_IMAGE}`.
  • meeting-bot-signed-in — the same bot under ``SIGNED_IN_BROWSER_IMAGE``, when one is named.

A Profile bundles the opaque Runnable with deployment defaults (idle/lifetime timeouts and a base env
the spec's env is layered on top of). Tests inject their own ProfileRegistry, so the eval never needs
a real image."""
from __future__ import annotations

import os
import shlex
from dataclasses import replace
from typing import Optional

from vexa_runtime.backends.k8s import placement as pod_scheduling
from vexa_runtime.backends.k8s.placement import PodScheduling
from vexa_runtime.profiles.registry import ProfileRegistry
from vexa_runtime.profiles.runnable import CLASS_LABEL, CredentialFile, Profile, Runnable
from vexa_runtime.profiles.sizing import classes_sized, profile_resources


#: The env var a meeting bot reads the node it runs on from (k8s backend, downward API).
NODE_NAME_ENV = "VEXA_NODE_NAME"


# Per-profile Pod placement on Kubernetes, read from the runtime's OWN env at boot (the chart renders
# it from runtime.workloadScheduling.<class>) and validated there: <prefix>NODE_SELECTOR,
# <prefix>TOLERATIONS, <prefix>PRIORITY_CLASS_NAME, <prefix>IMAGE_PULL_SECRETS. The prefix sits under
# RUNTIME_K8S_, which a spec's env can never set (spec.env.RUNTIME_OWNED_PREFIXES).
_SCHEDULING_ENV_PREFIX = {
    "meeting-bot": "RUNTIME_K8S_BOT_",
}


def _profile_scheduling(profile: str) -> PodScheduling:
    return pod_scheduling.from_env(_SCHEDULING_ENV_PREFIX[profile], os.environ)


#: The profile a SIGNED-IN meeting bot and a browser session run as: the meeting-bot
#: profile with its own image, ``SIGNED_IN_BROWSER_IMAGE``. Registered only when that image is named, so
#: a deployment that names none has exactly the profiles it had; every other bot keeps ``BROWSER_IMAGE``.
SIGNED_IN_PROFILE = "meeting-bot-signed-in"

#: Every profile a meeting bot runs as.
MEETING_BOT_PROFILES = ("meeting-bot", SIGNED_IN_PROFILE, "nextcloud-talk-bot", "discord-bot")

#: The host path of one file the operator's own bot image reads, and where the bot finds it.
BOT_SECRET_FILE_ENV = "RUNTIME_BOT_SECRET_FILE"
BOT_SECRET_TARGET = "/run/secrets/vexa-bot"


def bot_secret_file() -> Optional[CredentialFile]:
    """``RUNTIME_BOT_SECRET_FILE``, or None when unset. A path the daemon could not bind as named (it is
    relative, or a ``:`` would split it) is refused at boot, never dropped."""
    source = os.environ.get(BOT_SECRET_FILE_ENV, "").strip()
    if not source:
        return None
    if not source.startswith("/") or ":" in source:
        raise ValueError(f"{BOT_SECRET_FILE_ENV} must be an absolute host path without ':'")
    return CredentialFile(source=source, target=BOT_SECRET_TARGET)


def _meeting_bot_profile(name: str, image: str, bot_tuning_env: dict,
                         secret_file: Optional[CredentialFile] = None) -> "Profile":
    """The meeting-bot profile under ``name`` with ``image``: placement and resources stay the
    meeting-bot's (``_profile_scheduling`` / ``profile_resources`` keyed "meeting-bot")."""
    return Profile(
        name=name,
        runnable=Runnable(
            image=image,
            command=None,
            # A meeting bot joins DOCKER_NETWORK (meeting-api for its callbacks and uploads,
            # redis for its streams) and is given no model credential.
            labels={CLASS_LABEL: "bot"},
            # The node an attempt ran on, for the join retry's placement (k8s only).
            node_name_env=NODE_NAME_ENV,
            scheduling=_profile_scheduling("meeting-bot"),
            # As a process-backend child it joins no host group: it brings up its own
            # display and audio server (meetings/shared/deploy/lite/bin/vexa-bot-launch). It may create user
            # namespaces, which its browser's sandbox needs; no other child may.
            user_namespaces=True,
            # The bot image runs as a non-root uid (Chromium will not sandbox a root browser).
            run_as_non_root=True,
            secret_file=secret_file,
        ),
        idle_timeout_sec=0,  # 0 ⇒ managed externally; enforcement skips it
        base_env=bot_tuning_env,
        resources=profile_resources("meeting-bot"),
        resources_by_class=classes_sized("meeting-bot"),
    )


def default_registry() -> ProfileRegistry:
    """The real, deployment-shaped registry. Images come from env (no `:latest` fallback — a missing
    image surfaces as an empty string the backend rejects, matching 0.11's fail-visible stance)."""
    browser_image = os.environ.get("BROWSER_IMAGE", "")
    signed_in_image = os.environ.get("SIGNED_IN_BROWSER_IMAGE", "").strip()
    discord_bot_image = os.environ.get("DISCORD_BOT_IMAGE", "")
    bot_tuning_env = {
        key: os.environ[key]
        for key in (
            "BOT_ALONE_SILENCE_WINDOW_MS",
            "BOT_NEVER_HEARD_WINDOW_MS",
            "BOT_PEOPLE_STILL_HERE_WINDOW_MS",
            "BOT_MAX_ACTIVE_MS",
            "BOT_SPEAKER_MIN_AUDIO_SEC",
            "BOT_SPEAKER_SUBMIT_INTERVAL_SEC",
            "BOT_SPEAKER_CONFIRM_THRESHOLD",
            "BOT_SPEAKER_MAX_BUFFER_SEC",
            "BOT_SPEAKER_IDLE_TIMEOUT_SEC",
            "BOT_SPEAKER_MIN_FINAL_AUDIO_SEC",
            "BOT_STT_TIMEOUT_SEC",
            "BOT_TRANSCRIPTION_LATENCY",
            "BOT_STT_CONFIDENCE_FILTER",
            "BOT_TRANSCRIPT_RECONFIRM_SEC",
            "BOT_STT_HOTWORDS",
            "BOT_STT_PROMPT",
            "BOT_LANGUAGE_RECHECK_SEC",
            # The runtime's own stop grace: the bot's watchdog ends the process 2 s under it, before the kill.
            "RUNTIME_STOP_GRACE_SEC",
            # Google Meet knock policy (2 Nov 2026): Meet refuses a share of anonymous knocks at random;
            # how many knocks, the extra wait between them and the guest-state wipe are deployment
            # settings, so they change without a new bot image (meetings/bot/modules/join refusal.ts).
            "VEXA_GOOGLE_JOIN_MAX_KNOCKS",
            "VEXA_GOOGLE_REKNOCK_BACKOFF_MS",
            "VEXA_GOOGLE_REKNOCK_WIPE",
            # Whether bots accept, for the operator, that Google Meet records or transcribes the call.
            "VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE",
            # The longest a mixed call waits for a turn's first words, the size one signal tape may reach and
            # the size of the parts its sound is sent in, and the folder a bot writes its join pictures to.
            "VEXA_MISSED_OPEN_MS",
            "VEXA_CAPTURE_SIGNAL_MAX_BYTES",
            "VEXA_CAPTURE_SIGNAL_PART_BYTES",
            "VEXA_SCREENSHOT_DIR",
            # A failed bot's last console lines on its terminal callback (bot log-ring.ts).
            "VEXA_BOT_FAILURE_LOGS",
            # How long the Teams speaker sensor holds a silent source active, in ms.
            "VEXA_CSRC_INACTIVE_MS",
            # off = a bot in a Teams call without a sound stream does not ask to enter a second time.
            "VEXA_TEAMS_SECOND_ENTRY",
            # false = the bot's browser does not hide that it is automated.
            "BOT_HIDE_AUTOMATION",
            "RECORD_VIDEO", "RECORD_VIDEO_CODEC", "VIDEO_HWACCEL",
            # Keep the names and speaking times of the people in a finished meeting.
            "RETAIN_PARTICIPANTS",
            # The bot's OpenAI-compatible TTS: a bot spawned with voice_agent_enabled speaks
            # through it. The token is a deployment credential, like the transcription token the
            # invocation carries; it is never logged and never put in the invocation.
            "TTS_SERVICE_URL",
            "TTS_API_TOKEN",
            "TTS_VOICE",
            # The runtime's own wait between asking a bot to stop and killing it: the bot bounds its
            # leaving 2 s under it (bot orchestrator/signals.ts).
            "RUNTIME_STOP_GRACE_SEC",
        )
        if os.environ.get(key, "").strip()
    }
    # A Discord bot joins with the deployment's one bot token, so it is the deployment's setting and not a
    # field of the meeting's invocation. No other profile is given it.
    discord_bot_env = {key: os.environ[key] for key in ("DISCORD_TOKEN", "BOT_MAX_ACTIVE_MS", "BOT_STT_TIMEOUT_SEC")
                       if os.environ.get(key, "").strip()}
    nextcloud_env = {
        key: os.environ.get(key, "")
        for key in ("NEXTCLOUD_BOT_USER", "NEXTCLOUD_BOT_PASSWORD", "VEXA_NEXTCLOUD_HOSTS")
    }
    # Without the operator's secret file: only the meeting-bot profile itself is given that.
    meeting_bot = _meeting_bot_profile("meeting-bot", browser_image, bot_tuning_env)
    return ProfileRegistry(
        {
            # Meeting bot — Playwright browser; lifetime managed by meeting-api, so no idle timeout.
            # The bot's whole config arrives as one env var VEXA_BOT_CONFIG (invocation.v1).
            # No command: the shipped bot image already declares the launcher as its ENTRYPOINT
            # (meetings/bot/Dockerfile: ENTRYPOINT ["/app/entrypoint.sh"]), so every
            # backend must exec THAT and nothing else. A profile command here would either be a
            # harmless trailing arg (docker Cmd-append) or REPLACE the entrypoint with a path that
            # does not exist in the image (k8s `kubectl run --command` → StartError). Leaving it
            # empty makes docker (omit Cmd) and k8s (omit --command) both boot the image entrypoint
            # identically. The process backend (lite) never uses this default — it sets BOT_COMMAND
            # to its in-container launcher (meetings/shared/deploy/lite/bin/vexa-bot-launch), applied below.
            "meeting-bot": _meeting_bot_profile("meeting-bot", browser_image, bot_tuning_env, bot_secret_file()),
            **({SIGNED_IN_PROFILE: _meeting_bot_profile(SIGNED_IN_PROFILE, signed_in_image, bot_tuning_env)}
               if signed_in_image else {}),
            # The meeting bot plus the deployment's Nextcloud login: only nextcloud_talk spawns carry it.
            "nextcloud-talk-bot": replace(meeting_bot, name="nextcloud-talk-bot", locked_env=nextcloud_env),
            # The Discord bot (meetings/discord-bot): a Python service, no browser. A bot like
            # the others for placement, network and lifetime (meeting-api stops it).
            "discord-bot": Profile(
                name="discord-bot",
                runnable=Runnable(
                    image=discord_bot_image,
                    command=["python", "-m", "discord_bot"],
                    labels={CLASS_LABEL: "bot"},
                    scheduling=_profile_scheduling("meeting-bot"),
                    run_as_non_root=True,
                ),
                idle_timeout_sec=0,
                base_env=discord_bot_env,
                resources=profile_resources("discord-bot"),
            ),
        }
    )


# Per-deployment command overrides: env var → the profile whose Runnable.command it replaces. Under
# the container backends the meeting-bot command is empty (the image ENTRYPOINT is authoritative); a process-backend deployment (single-host `lite`) has
# no image ENTRYPOINT to lean on, so it MUST point this at the in-container launcher that wires the right
# venv/PYTHONPATH/cwd before exec'ing the same workload (the process backend requires a command).
_COMMAND_OVERRIDE_ENV = {
    "meeting-bot": "BOT_COMMAND",
    SIGNED_IN_PROFILE: "BOT_COMMAND",
    "nextcloud-talk-bot": "BOT_COMMAND",
    "discord-bot": "DISCORD_BOT_COMMAND",
}


def apply_command_overrides(registry: ProfileRegistry) -> ProfileRegistry:
    """Return a registry whose profile commands honor the env overrides in ``_COMMAND_OVERRIDE_ENV``.
    Additive + opt-in: a profile is rebuilt ONLY when its env var is set to a non-empty value (parsed
    shlex-style, so `/usr/local/bin/foo --flag` → the argv list Popen needs); with no overrides set
    (docker/k8s default) the registry is returned with every profile's original command intact."""
    rebuilt: dict[str, Profile] = {}
    for name in registry.names():
        profile = registry.get(name)
        env_name = _COMMAND_OVERRIDE_ENV.get(name)
        raw = os.environ.get(env_name, "").strip() if env_name else ""
        if raw:
            profile = replace(profile, runnable=replace(profile.runnable, command=shlex.split(raw)))
        rebuilt[name] = profile
    return ProfileRegistry(rebuilt)
