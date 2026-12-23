"""Profile → Runnable registry. A `profile` is opaque in runtime.v1 (P11); the kernel resolves it to
HOW to run it — an `image` (container backends) and/or a `command` (process backend / container
override). The contract never sees this; it's kernel config (policy), per deployment.

This is the REAL registry (it replaces the old `test-sleep` stub). It resolves the workload kinds
the control plane spawns, derived from 0.11's `profiles.yaml`:

  • meeting-bot — image `${BROWSER_IMAGE}`, the bot's constructor delivered as one env var
                 `VEXA_BOT_CONFIG` (invocation.v1 / ADR-0002).
  • nextcloud-talk-bot — the meeting bot plus the deployment's Nextcloud login, locked against the spec.
  • agent      — the Claude Code agent; env mirrors runtime.v1 golden `spec-agent.json`
                 (scoped identity token + workspace repo/ref/path).

A Profile bundles the opaque Runnable with deployment defaults (idle/lifetime timeouts and a base env
the spec's env is layered on top of). Tests inject their own ProfileRegistry, so the eval never needs
a real image."""
from __future__ import annotations

import os
import shlex
from dataclasses import replace
from typing import Mapping, Optional

from vexa_runtime.backends.k8s import placement as pod_scheduling
from vexa_runtime.backends.k8s.placement import PodScheduling
from vexa_runtime.profiles.registry import ProfileRegistry
from vexa_runtime.profiles.runnable import CLASS_LABEL, CredentialFile, Profile, Runnable, SourceMount
from vexa_runtime.profiles.sizing import classes_sized, profile_resources
from vexa_runtime.spec.env import CODEX_HOME_ENV, WORKER_CODEX_HOME, WORKER_FORWARD_ENV


#: The env var a meeting bot reads the node it runs on from (k8s backend, downward API).
NODE_NAME_ENV = "VEXA_NODE_NAME"


def worker_image_for(agent_image: str) -> str:
    """The image a SPAWNED agent worker runs under — the DEDICATED worker build
    (core/agent/worker/Dockerfile: claude-code + node + the `worker` package), NOT the agent-api
    control-plane image (which ships no `worker` module and cannot serve a dispatch). Env-configurable
    via `AGENT_WORKER_IMAGE`; defaults to the agent-api image's repo with `-api` swapped for `-worker`
    (preserving the `:${IMAGE_TAG}` tag), e.g. `vexaai/vexa-agent-api:dev` → `vexaai/vexa-agent-worker:dev`.
    Falls back to the agent-api image itself when no derivation is possible (empty/odd name)."""
    override = os.environ.get("AGENT_WORKER_IMAGE", "").strip()
    if override:
        return override
    if not agent_image:
        return agent_image
    repo, sep, tag = agent_image.partition(":")  # split off the tag, keep it
    if repo.endswith("-agent-api"):
        repo = repo[: -len("-agent-api")] + "-agent-worker"
    elif repo.endswith("agent-api"):
        repo = repo[: -len("agent-api")] + "agent-worker"
    else:
        return agent_image  # can't derive a distinct name → keep agent-api (fail-safe)
    return f"{repo}{sep}{tag}"


# Per-profile Pod placement on Kubernetes, read from the runtime's OWN env at boot (the chart renders
# it from runtime.workloadScheduling.<class>) and validated there: <prefix>NODE_SELECTOR,
# <prefix>TOLERATIONS, <prefix>PRIORITY_CLASS_NAME, <prefix>IMAGE_PULL_SECRETS. The prefix sits under
# RUNTIME_K8S_, which a spec's env can never set (workload_env.RUNTIME_OWNED_PREFIXES).
_SCHEDULING_ENV_PREFIX = {
    "meeting-bot": "RUNTIME_K8S_BOT_",
    "agent": "RUNTIME_K8S_AGENT_WORKER_",
}


def _profile_scheduling(profile: str) -> PodScheduling:
    return pod_scheduling.from_env(_SCHEDULING_ENV_PREFIX[profile], os.environ)


#: The claude CLI's credential file, relative to its config directory (``~/.claude``).
CLAUDE_CREDENTIALS_FILENAME = ".credentials.json"


def host_claude_credentials(env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """The path of the claude subscription credential the operator configured, as the runtime's
    substrate sees it (a docker-host path for docker, an in-container path for the process backend).

    ``HOST_CLAUDE_CREDENTIALS`` (the file) wins when set; otherwise it is derived from
    ``HOST_CLAUDE_DIR`` (the host's ``~/.claude``), which is the mount shape that survives a token
    refresh — the CLI replaces ``.credentials.json`` by ``rename(2)``, i.e. with a NEW INODE, and a
    single-FILE bind is pinned to the inode it was created with. ``None`` = no subscription file
    configured (an API-style key may still be brokered as env)."""
    env = os.environ if env is None else env
    explicit = (env.get("HOST_CLAUDE_CREDENTIALS") or "").strip()
    if explicit:
        return explicit
    host_dir = (env.get("HOST_CLAUDE_DIR") or "").strip()
    return f"{host_dir.rstrip('/')}/{CLAUDE_CREDENTIALS_FILENAME}" if host_dir else None


def configured_credentials(env: Optional[Mapping[str, str]] = None) -> tuple[CredentialFile, ...]:
    """The model-SUBSCRIPTION files the operator configured for the runtime to hand to workers (never
    an API key: those reach no worker, H5/W1) —
    the one place that knows which harness reads which file: the claude CLI's credential
    (``HOST_CLAUDE_CREDENTIALS`` / ``HOST_CLAUDE_DIR``) and the Codex ``auth.json``
    (``HOST_CODEX_CREDENTIALS``, inside ``WORKER_CODEX_HOME`` in a container, ``~/.codex`` for a
    process-backend child)."""
    env = os.environ if env is None else env
    files: list[CredentialFile] = []
    claude = host_claude_credentials(env)
    if claude:
        files.append(CredentialFile(source=claude, target=f"/root/.claude/{CLAUDE_CREDENTIALS_FILENAME}",
                                    home_path=f".claude/{CLAUDE_CREDENTIALS_FILENAME}"))
    codex = (env.get("HOST_CODEX_CREDENTIALS") or "").strip()
    if codex:
        files.append(CredentialFile(source=codex, target=f"{WORKER_CODEX_HOME}/auth.json",
                                    home_path=".codex/auth.json"))
    return tuple(files)


#: What an agent worker image running as root keeps: it hands the model's tools a user of their own
#: (SETUID, SETGID), grants that user the turn's workspaces by group and setgid directories (CHOWN,
#: FOWNER, FSETID), reads and commits what the tools wrote (DAC_OVERRIDE), and stops the tools'
#: process (KILL). A meeting bot needs none.
WORKER_CAPABILITIES = ("CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETUID")

#: The profile a SIGNED-IN meeting bot and a browser session run as (prod rung MVP0): the meeting-bot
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
            # As a process-backend child it joins no host group: it brings up its own
            # display and audio server (meetings/shared/deploy/lite/bin/vexa-bot-launch). It may create user
            # namespaces, which its browser's sandbox needs; no other child may.
            scheduling=_profile_scheduling("meeting-bot"),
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
    agent_image = os.environ.get("AGENT_IMAGE", "")
    discord_bot_image = os.environ.get("DISCORD_BOT_IMAGE", "")
    # Workers run their OWN image (see worker_image_for — core/agent/worker/Dockerfile, not the
    # agent-api image). The Docker backend ensures it is present at startup, pulling it when absent
    # (build_production_app → DockerBackend.ensure_worker_image).
    agent_worker_image = worker_image_for(agent_image)
    bot_tuning_env = {
        key: os.environ[key]
        for key in (
            "BOT_ALONE_SILENCE_WINDOW_MS",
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
            # Google Meet knock policy (2 Nov 2026): Meet refuses a share of anonymous knocks at random;
            # how many knocks, the extra wait between them and the guest-state wipe are deployment
            # settings, so they change without a new bot image (meetings/bot/modules/join refusal.ts).
            "VEXA_GOOGLE_JOIN_MAX_KNOCKS",
            "VEXA_GOOGLE_REKNOCK_BACKOFF_MS",
            "VEXA_GOOGLE_REKNOCK_WIPE",
            # Whether bots accept, for the operator, that Google Meet records or transcribes the call.
            "VEXA_GOOGLE_ACCEPT_RECORDING_NOTICE",
            # The longest a mixed call waits for a turn's first words, the size one signal tape may reach,
            # and the folder a bot writes its join pictures to.
            "VEXA_MISSED_OPEN_MS",
            "VEXA_CAPTURE_SIGNAL_MAX_BYTES",
            "VEXA_SCREENSHOT_DIR",
            # A failed bot's last console lines on its terminal callback (bot log-ring.ts).
            "VEXA_BOT_FAILURE_LOGS",
                # How long the Teams speaker sensor holds a silent source active, in ms.
            "VEXA_CSRC_INACTIVE_MS",
            # false = the bot's browser does not hide that it is automated.
            "BOT_HIDE_AUTOMATION",
            "RECORD_VIDEO", "RECORD_VIDEO_CODEC", "VIDEO_HWACCEL",
            # Keep the names and speaking times of the people in a finished meeting.
            "RETAIN_PARTICIPANTS",
            # The bot's OpenAI-compatible TTS (#1866): a bot spawned with voice_agent_enabled speaks
            # through it. The token is a deployment credential, like the transcription token the
            # invocation carries; it is never logged and never put in the invocation.
            "TTS_SERVICE_URL",
            "TTS_API_TOKEN",
            "TTS_VOICE",
        )
        if os.environ.get(key, "").strip()
    }
    # A Discord bot joins with the deployment's one bot token, so it is the deployment's setting and not a
    # field of the meeting's invocation. No other profile is given it.
    discord_bot_env = {key: os.environ[key] for key in ("DISCORD_TOKEN", "BOT_MAX_ACTIVE_MS")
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
            # Claude Code agent — the in-container worker harness (worker): consumes the
            # dispatch from env, runs the governed turn over the mounted workspace, XADDs UnitEvents to
            # unit:<id>:out, serves unit:<id>:in until idle. Continuity is the session file in the
            # workspace, so a reaped+respawned container resumes instantly.
            "agent": Profile(
                name="agent",
                runnable=Runnable(
                    image=agent_worker_image,
                    command=["python", "-m", "worker"],
                    # An agent worker joins its own network (gateway, the model proxy, redis,
                    # flows-api — no internal service) and receives the deployment's dials. NO API KEY
                    # is among them (H5/W1): a worker's model requests go through the model proxy with
                    # its turn's token. What the runtime does hand it is the deployment's SUBSCRIPTION
                    # file, for the vendor's own CLI to read from its own path — a consumer credential
                    # is never moved into a proxy (shared/docs/docs/model-credentials-licensing.mdx).
                    labels={CLASS_LABEL: "worker"},
                    network_env="DOCKER_WORKER_NETWORK",
                    forward_env=WORKER_FORWARD_ENV,
                    credential_mounts=True,
                    credential_files=configured_credentials(),
                    # The Codex home is the runtime's to name: a credential is mounted at
                    # <it>/auth.json, and the worker and the Codex CLI read CODEX_HOME.
                    credential_env={CODEX_HOME_ENV: WORKER_CODEX_HOME},
                    capabilities=WORKER_CAPABILITIES,
                    source_mount=SourceMount(env="VEXA_AGENT_SRC_MOUNT", target="/app/src/agent_api",
                                             pythonpath="/app/src/agent_api:/app"),
                    scheduling=_profile_scheduling("agent"),
                ),
                # The worker ends itself after VEXA_IDLE_TIMEOUT_SEC without a request. The runtime hears of no
                # activity, so a limit here would stop a worker in the middle of its turn.
                idle_timeout_sec=0,
                max_lifetime_sec=0,
                base_env={},
                resources=profile_resources("agent"),
            ),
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
# the container backends the meeting-bot command is empty (the image ENTRYPOINT is authoritative) and
# the agent command is the image's launch argv; a process-backend deployment (single-host `lite`) has
# no image ENTRYPOINT to lean on, so it MUST point these at in-container launchers that wire the right
# venv/PYTHONPATH/cwd before exec'ing the same workload (the process backend requires a command).
_COMMAND_OVERRIDE_ENV = {
    "meeting-bot": "BOT_COMMAND",
    SIGNED_IN_PROFILE: "BOT_COMMAND",
    "nextcloud-talk-bot": "BOT_COMMAND",
    "agent": "AGENT_WORKER_COMMAND",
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
