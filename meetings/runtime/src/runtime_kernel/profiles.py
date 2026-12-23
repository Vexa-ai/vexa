"""Profile → Runnable registry. A `profile` is opaque in runtime.v1 (P11); the kernel resolves it to
HOW to run it — an `image` (container backends) and/or a `command` (process backend / container
override). The contract never sees this; it's kernel config (policy), per deployment.

This is the REAL registry (it replaces the old `test-sleep` stub). It resolves the workload kinds
the control plane spawns, derived from 0.11's `profiles.yaml`:

  • meeting-bot — image `${BROWSER_IMAGE}`, the bot's constructor delivered as one env var
                 `VEXA_BOT_CONFIG` (invocation.v1 / ADR-0002).
  • nextcloud-talk-bot — the meeting bot plus the deployment's Nextcloud login, locked against the spec.
  • discord-bot — the Discord bot, a Python service under `${DISCORD_BOT_IMAGE}`.
  • meeting-bot-signed-in — the same bot under ``SIGNED_IN_BROWSER_IMAGE``, when one is named.

A Profile bundles the opaque Runnable with deployment defaults (idle/lifetime timeouts and a base env
the spec's env is layered on top of). Tests inject their own ProfileRegistry, so the eval never needs
a real image."""
from __future__ import annotations

import math
import os
import shlex
from dataclasses import dataclass, field, replace
from typing import Mapping, Optional

from pydantic import Field, model_validator

from . import pod_scheduling
from .models import Resources
from .pod_scheduling import PodScheduling


#: The env var a meeting bot reads the node it runs on from (k8s backend, downward API).
NODE_NAME_ENV = "VEXA_NODE_NAME"
#: The label a workload's class rides on, on every substrate (container labels, Pod labels). The
#: chart's NetworkPolicies select on it. Its values are profile data (``default_registry``) — never
#: taken from the caller's spec or workload id.
CLASS_LABEL = "vexa.role"


@dataclass(frozen=True)
class SourceMount:
    """A development hot-mount: the host path in the runtime setting ``env`` is bound read-only at
    ``target`` (container backends), which becomes the working directory and heads ``pythonpath``."""

    env: str
    target: str
    pythonpath: str


@dataclass(frozen=True)
class CredentialFile:
    """A credential file the runtime hands to a workload whose profile asks for credentials.

    ``source`` is the file as the runtime's substrate sees it (a docker-host path the daemon binds;
    a path the process backend reads). ``target`` is where a container workload finds it (absolute).
    ``home_path`` is where a process-backend child finds it, relative to its private HOME; empty means
    the file is for containers only."""

    source: str
    target: str
    home_path: str = ""


@dataclass(frozen=True)
class Runnable:
    """How to run one kind of workload, and what the runtime gives it beyond its spec.

    Everything past ``image``/``command`` is profile data that every backend applies the same way, so
    no backend knows what kind of workload it is starting: which labels it carries, which network it
    joins, which of the runtime's own settings are forwarded into it, whether the runtime's
    credential files are mounted into it, and (on Kubernetes) where its Pods are placed."""

    image: Optional[str] = None
    command: Optional[list[str]] = None
    #: Labels the workload carries on its substrate.
    labels: Mapping[str, str] = field(default_factory=dict)
    #: The runtime setting naming the container network this workload joins. Unset, or empty in the
    #: runtime's environment ⇒ ``DOCKER_NETWORK``.
    network_env: Optional[str] = None
    #: Settings forwarded from the runtime's own environment into the workload, unless the spec
    #: already sets them.
    forward_env: tuple[str, ...] = ()
    #: The workload receives the runtime's configured credentials: ``credential_files`` and
    #: ``credential_env`` below, and on k8s the ``RUNTIME_K8S_SECRET_MOUNTS`` Secrets. A profile
    #: without it (a meeting bot) is given none.
    credential_mounts: bool = False
    #: A development hot-mount the docker backend applies when its runtime setting is set.
    source_mount: Optional[SourceMount] = None
    #: Where the k8s backend places this workload's Pods (node selector, tolerations, priority
    #: class, image pull secrets) — operator configuration read at boot, never from a spec.
    scheduling: PodScheduling = field(default_factory=PodScheduling)
    #: The env var the k8s backend fills with the node the Pod runs on (downward API
    #: ``spec.nodeName``), so the workload can report it; ``None`` ⇒ none. A meeting bot reports it on
    #: a join failure, and meeting-api places the next attempt on another node.
    node_name_env: Optional[str] = None
    #: The credential files the runtime hands this workload (see :class:`CredentialFile`).
    credential_files: tuple[CredentialFile, ...] = ()
    #: One file of the operator's own, bound read-only into this workload by the docker backend. It is
    #: apart from the runtime's credentials above: a profile with it still receives none of those.
    secret_file: Optional[CredentialFile] = None
    #: Settings a container workload that receives credentials is given, unless its spec sets them
    #: (where its harness finds the files). A process-backend child has a private HOME instead.
    credential_env: Mapping[str, str] = field(default_factory=dict)
    #: The host groups a process-backend child joins besides its own (by name; one the host lacks is
    #: skipped). Container backends ignore it.
    process_groups: tuple[str, ...] = ()
    #: A process-backend child may create user namespaces (a meeting bot: Chromium's sandbox is built
    #: on one). Every other child of a root process backend loses that ability before it runs
    #: (runtime_kernel.userns). Container backends leave it to the container's seccomp profile.
    user_namespaces: bool = False
    #: The Linux capabilities a container workload keeps; every other one is dropped, and it can gain
    #: none (docker ``no-new-privileges``, k8s ``allowPrivilegeEscalation: false``, seccomp
    #: ``RuntimeDefault``). A process-backend child keeps none: it is not root.
    capabilities: tuple[str, ...] = ()
    #: The image runs as a non-root user, so k8s may require it (``runAsNonRoot``).
    run_as_non_root: bool = False


class ProfileResources(Resources):
    """A profile's deployment sizing: runtime.v1 ``Resources`` plus a CPU limit above the CPU
    request. Kernel config, never contract — a ``WorkloadSpec`` parses ``resources`` as plain
    ``Resources``, which forbids this field, so only the deployment can set it.

    The request stays the reservation the scheduler packs on; the limit lets the workload burst
    onto a node's idle cores. It needs a positive CPU request: a Kubernetes container that declares
    a CPU limit and no request is given a request equal to the limit."""

    cpuLimit: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _limit_covers_request(self) -> "ProfileResources":
        if self.cpuLimit is not None and not (self.cpu and self.cpu <= self.cpuLimit):
            raise ValueError(
                f"cpuLimit {self.cpuLimit} needs a positive cpu request no greater than it, "
                f"got {self.cpu}"
            )
        return self


@dataclass(frozen=True)
class Profile:
    """An opaque workload kind: how to run it (Runnable) plus deployment defaults."""

    name: str
    runnable: Runnable
    idle_timeout_sec: Optional[int] = None
    max_lifetime_sec: Optional[int] = None
    # Base env the profile always sets; the spec's env is layered on top at create() time.
    base_env: dict[str, str] = field(default_factory=dict)
    # Env the spec can never override (a deployment credential).
    locked_env: dict[str, str] = field(default_factory=dict)
    # Deployment-wide sizing for THIS workload class, independent of every other class (the chart
    # renders it per profile). Applied at create() when the caller emits no resources of its own;
    # an explicit spec.resources always wins. None ⇒ unsized (the optional contract preserved).
    resources: Optional[Resources] = None
    # The sizing of a spec's ``resourceClass``, for the classes the deployment sizes on their own; any
    # other class, or none, takes ``resources``.
    resources_by_class: dict[str, Optional[Resources]] = field(default_factory=dict)

    def resources_for(self, resource_class: Optional[str]) -> Optional[Resources]:
        """The deployment's sizing for a spawn of ``resource_class``."""
        if resource_class and resource_class in self.resources_by_class:
            return self.resources_by_class[resource_class]
        return self.resources


class ProfileRegistry:
    """Resolves a profile name → Runnable (what the kernel needs) and exposes the full Profile
    (for enforcement defaults). Unknown names resolve to None so the kernel returns the 400 the
    contract expects."""

    def __init__(self, runnables_or_profiles) -> None:
        self._profiles: dict[str, Profile] = {}
        for name, value in runnables_or_profiles.items():
            if isinstance(value, Profile):
                self._profiles[name] = value
            elif isinstance(value, Runnable):
                self._profiles[name] = Profile(name=name, runnable=value)
            else:
                raise TypeError(f"profile {name!r}: expected Profile or Runnable, got {type(value)}")

    def resolve(self, name: str) -> Optional[Runnable]:
        profile = self._profiles.get(name)
        return profile.runnable if profile else None

    def get(self, name: str) -> Optional[Profile]:
        return self._profiles.get(name)

    def names(self) -> list[str]:
        return list(self._profiles)


def network_envs(registry: "ProfileRegistry") -> tuple[str, ...]:
    """The runtime settings naming the networks this registry's workloads join (besides
    ``DOCKER_NETWORK``) — what the docker backend scopes discovery by."""
    keys = (registry.get(n).runnable.network_env for n in registry.names())
    return tuple(dict.fromkeys(k for k in keys if k))


# Per-profile spawned-workload sizing, read from the runtime's OWN env (the chart renders it from
# runtime.workloadResources.<class>).
_RESOURCE_ENV = {
    "meeting-bot": ("RUNTIME_BOT_CPU", "RUNTIME_BOT_MEMORY_MB"),
    "discord-bot": ("RUNTIME_DISCORD_BOT_CPU", "RUNTIME_DISCORD_BOT_MEMORY_MB"),
}

# A CPU limit above the class's CPU request. Unset ⇒ the limit equals the request. Only the meeting
# bot has one: a live browser's CPU demand comes in bursts above its average, so it reserves its
# average and bursts onto the node's idle cores.
_CPU_LIMIT_ENV = {
    "meeting-bot": "RUNTIME_BOT_CPU_LIMIT",
}


def _numeric_env(key: str, cast):
    """One resource knob from env. Unset/empty ⇒ None (unsized). A non-numeric value is FATAL:
    a resource constraint silently dropped is exactly the defect this seam closes — an unsized Pod
    that a quota-controlled namespace rejects, or admits without the bound the operator asked for."""
    raw = os.environ.get(key, "").strip()
    if not raw:
        return None
    try:
        return cast(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be numeric, got {raw!r}") from exc


#: The smallest CPU a Pod can declare: Kubernetes quantities are whole millicores.
MIN_CPU = 0.001


#: The meeting-bot classes (a spawn's platform) the deployment may size on their own:
#: ``RUNTIME_BOT_CPU_<CLASS>``, ``RUNTIME_BOT_CPU_LIMIT_<CLASS>`` and ``RUNTIME_BOT_MEMORY_MB_<CLASS>``,
#: each falling back to its key without the class. A class none of them names is sized as the profile.
#: A ``test_room_<platform>`` class is a test-room bot (meeting-api names it only for the one account
#: its operator configures): sized by its own keys (``RUNTIME_BOT_CPU_TEST_ROOM_GOOGLE_MEET`` …), with
#: the same fallback, and placed by ``pod_scheduling``'s test-room settings.
BOT_RESOURCE_CLASSES = ("google_meet", "teams", "zoom",
                        "test_room_google_meet", "test_room_teams", "test_room_zoom")


def _class_key(key: str, resource_class: Optional[str]) -> str:
    """``key`` for ``resource_class`` when the runtime's env sets it, else ``key`` itself."""
    if not resource_class:
        return key
    own = f"{key}_{resource_class.upper()}"
    return own if os.environ.get(own, "").strip() else key


def _classes_sized(profile: str) -> dict[str, Optional[Resources]]:
    """The sizing of each class the runtime's env names a key of its own for (meeting bot only)."""
    if profile != "meeting-bot":
        return {}
    keys = (*_RESOURCE_ENV[profile], _CPU_LIMIT_ENV[profile])
    return {c: _profile_resources(profile, c) for c in BOT_RESOURCE_CLASSES
            if any(_class_key(k, c) != k for k in keys)}


def _profile_resources(profile: str, resource_class: Optional[str] = None) -> Optional[Resources]:
    cpu_key, mem_key = (_class_key(k, resource_class) for k in _RESOURCE_ENV[profile])
    cpu = _numeric_env(cpu_key, float)
    if cpu is not None and 0 < cpu < MIN_CPU:
        # it would be declared as "0m": a Pod that asks for no CPU, not the small one asked for
        raise ValueError(f"{cpu_key} must be 0 (unset) or at least {MIN_CPU} (1m), got {cpu!r}")
    memory_mb = _numeric_env(mem_key, int)
    limit_key = _class_key(_CPU_LIMIT_ENV[profile], resource_class) if profile in _CPU_LIMIT_ENV else None
    cpu_limit = _numeric_env(limit_key, float) if limit_key else None
    if cpu_limit is not None:
        # Fatal at boot, never at spawn: Kubernetes rejects a Pod whose CPU request exceeds its
        # limit, and silently requests the whole limit when no request is declared.
        if not math.isfinite(cpu_limit) or cpu_limit <= 0:
            raise ValueError(f"{limit_key} must be a positive number of cores, got {cpu_limit!r}")
        if not cpu or cpu <= 0:
            raise ValueError(f"{limit_key} needs a positive {cpu_key} request, got {cpu!r}")
        if cpu_limit < cpu:
            raise ValueError(f"{limit_key} ({cpu_limit}) must be at least {cpu_key} ({cpu})")
        return ProfileResources(cpu=cpu, memoryMb=memory_mb, cpuLimit=cpu_limit)
    if cpu is None and memory_mb is None:
        return None
    return Resources(cpu=cpu, memoryMb=memory_mb)


# Per-profile Pod placement on Kubernetes, read from the runtime's OWN env at boot (the chart renders
# it from runtime.workloadScheduling.<class>) and validated there: <prefix>NODE_SELECTOR,
# <prefix>TOLERATIONS, <prefix>PRIORITY_CLASS_NAME, <prefix>IMAGE_PULL_SECRETS. The prefix sits under
# RUNTIME_K8S_, which a spec's env can never set (workload_env.RUNTIME_OWNED_PREFIXES).
_SCHEDULING_ENV_PREFIX = {
    "meeting-bot": "RUNTIME_K8S_BOT_",
}


def _profile_scheduling(profile: str) -> PodScheduling:
    return pod_scheduling.from_env(_SCHEDULING_ENV_PREFIX[profile], os.environ)


#: The spec's own model route, and the one value of it that is the deployment's SUBSCRIPTION. A
#: workload whose spec does not name it is handed no subscription file.
MODEL_ROUTE_ENV = "VEXA_MODEL_ROUTE"
ROUTE_SUBSCRIPTION = "subscription"


def hands_subscription(runnable: "Runnable", env: Mapping[str, str]) -> bool:
    """Whether this workload receives the runtime's subscription credentials — its profile's files
    and, on k8s, the ``RUNTIME_K8S_SECRET_MOUNTS`` Secrets: a profile that asks for credentials, on
    a spec whose model route is the subscription. A spec can only withhold them; the files
    themselves are the operator's."""
    return runnable.credential_mounts and (env.get(MODEL_ROUTE_ENV) or "") == ROUTE_SUBSCRIPTION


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
    meeting-bot's (``_profile_scheduling`` / ``_profile_resources`` keyed "meeting-bot")."""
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
        resources=_profile_resources("meeting-bot"),
        resources_by_class=_classes_sized("meeting-bot"),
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
                resources=_profile_resources("discord-bot"),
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
