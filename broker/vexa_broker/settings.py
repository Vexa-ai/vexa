"""Deployment configuration, read once from the environment (config.v1.json is the declaration).

`load()` refuses a configuration the broker cannot honour — no role keys, no store, an unknown
backend, no gateway identity key — with one ConfigError naming each problem, so a bad deployment stops at boot instead of
at the first request. Keys are read by path on every use (a rotated key file takes effect without
a restart); only their presence is checked here.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Mapping, Optional
from urllib.parse import urlsplit

from cryptography.exceptions import UnsupportedAlgorithm

from .door import pq_sig
from .config_preflight import ConfigError
from .outside.internal_gateway import InternalGateway, parse as parse_gateway
from .outside.signed_list import IMAGE_KEY, public_key
from .store import address_allowed


#: What a recap may cost, by model: US dollars per million tokens in and out. A model that is not here cannot be set.
RECAP_PRICES = {"claude-opus-5-6": (4, 20), "claude-opus-5-5": (4, 20), "claude-sonnet-5-6": (2, 10)}
#: Where the provider may work on a recap, and what that costs in percent of the price.
RECAP_REGIONS = {"us": 110, "global": 100}
#: How much work the model puts into a recap. The levels above these write more than a recap may take.
RECAP_EFFORTS = ("low", "medium", "high")


@dataclass(frozen=True)
class Recap:
    """calls/recap.py: whether recaps are made, with which key and model, and the most they may take."""
    on: bool = False
    not_before: Optional[float] = None                    # Unix seconds; None: no time is named, and no recap is made
    key_file: str = ""
    model: str = "claude-sonnet-5-6"
    characters: int = 400_000
    region: str = "us"
    effort: str = "medium"
    tokens_out: int = 12_000
    tokens_person: int = 500_000
    tokens_all: int = 5_000_000

    def cost(self, given: int, made: int) -> int:
        """millionths of a US dollar, rounded up"""
        into, out = RECAP_PRICES[self.model]
        return -(-(given * into + made * out) * RECAP_REGIONS[self.region] // 100)


@dataclass(frozen=True)
class Settings:
    state_dir: Path
    key_files: Mapping[str, str]
    # the bot-account door's own key (bots/door.py), kept apart from `key_files`: no other route knows the role. Empty: no such door.
    bots_key_file: str = ""
    # the git role's key (own_caller/routes_git.py), read by the deployment `own` alone. Empty: no such route.
    git_key_file: str = ""
    store: str = "local"
    store_key_file: str = ""
    openbao_addr: str = ""
    openbao_token_file: str = ""
    openbao_mount: str = "connections"
    google_client_id: str = ""
    google_client_secret: str = ""
    # the OAuth engine (providers.py): {client name: allow-list} from VEXA_OAUTH_CLIENTS_FILE (oauth_clients.v1), and {client name:
    # (id, secret file)} from CLIENT_ENV. Empty: no Connection's OAuth is used.
    oauth_allow: Mapping[str, dict] = field(default_factory=dict)
    oauth_clients: Mapping[str, tuple] = field(default_factory=dict)
    product_redirect: str = ""
    # connect/own_app.py: this deployment's public origin (https://<host>), whose /api/auth/callback/own is the redirect a person registers
    # in their own OAuth app. Unset: no own OAuth app can be connected.
    public_origin: str = ""
    # gateway-identity.v1: the gateway's Ed25519 PUBLIC key. Every agent-role call must carry the
    # gateway's signature over the person it acts for; the broker can check it and cannot make one.
    identity_public_key_file: str = ""
    # post-quantum migration: off (v1 only), accept (v1, or v2 with both halves valid), require (v2 only); the gateway's ML-DSA-65
    # public key file (one or more PEMs, matched by kid) is read only when the mode is not off
    pq_mode: str = "off"
    identity_pq_public_key_file: str = ""
    # broker.v1 Connections (connections/catalog.py): the id of the one Collection whose vouched Connection nodes the broker runs.
    # Unset: no Connection is read, and the request door serves Gmail's mailboxes only, as before.
    connections_collection: str = ""
    # internal_gateway.py: the one address inside this deployment a person's own key may be sent to. None: public addresses only.
    internal_gateway: Optional[InternalGateway] = None
    # outside/signed_list.py: a folder or an https address with current, <number>.json and <number>.sig, and the public key
    # they are checked with.
    # Unset: the image's own documents, and nothing is read again.
    outside_list: str = ""
    outside_list_key_file: str = ""
    recap: Recap = field(default_factory=Recap)
    # bots/livekit.py: a person's own LiveKit server kept behind the bots door. Off: the route takes `delete` alone, so
    # a server kept while it was on can still be destroyed; save, read and listen are refused.
    livekit_servers: bool = False


ALLOW_ENV = "VEXA_OAUTH_CLIENTS_FILE"
#: the retired oauth_pins.v1 file's env (a pin per Connection name, in older images): never read as pins, only to refuse a boot that still
#: sets it without ALLOW_ENV, so an image rolled ahead of its env and ConfigMap stops instead of running with OAuth off
RETIRED_ENV = "VEXA_OAUTH_PINS_FILE"
CLIENT_ENV = ("VEXA_OAUTH_CLIENT_<NAME>_ID", "VEXA_OAUTH_CLIENT_<NAME>_SECRET_FILE")


def _env(env: Mapping[str, str], key: str, default: str = "") -> str:
    return (env.get(key) or default).strip()


def _caller_problems(settings: Settings, deployment: str) -> list:
    """The keys a deployment's callers sign with: a broker that serves only bot accounts has one caller and needs its key alone."""
    if deployment == "bots":
        return [] if settings.bots_key_file else ["VEXA_CONNECTIONS_ROUTES=bots needs VEXA_CONNECTIONS_BOTS_KEY_FILE"]
    problems = [f"VEXA_CONNECTIONS_{role.upper()}_KEY_FILE must name the {role} role's key (no {role}-role call can be verified "
                "without it)" for role in ("agent", "human") if not settings.key_files[role]]
    if not settings.identity_public_key_file:
        problems.append("VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE must name the gateway's identity public key "
                        "(no agent-role call can be verified without it)")
    return problems


def _store_problems(settings: Settings) -> list:
    problems = []
    if settings.store == "local" and not settings.store_key_file:
        problems.append("VEXA_CONNECTIONS_STORE=local needs VEXA_CONNECTIONS_STORE_KEY_FILE")
    elif settings.store == "openbao" and not (settings.openbao_addr and settings.openbao_token_file):
        problems.append("VEXA_CONNECTIONS_STORE=openbao needs VEXA_CONNECTIONS_OPENBAO_ADDR and "
                        "VEXA_CONNECTIONS_OPENBAO_TOKEN_FILE")
    elif settings.store == "openbao" and not address_allowed(settings.openbao_addr):
        problems.append("VEXA_CONNECTIONS_OPENBAO_ADDR must be https:// (plain http:// only to a loopback "
                        "address on this host), with no credentials, query or fragment")
    elif settings.store not in ("local", "openbao"):
        problems.append("VEXA_CONNECTIONS_STORE must be `local` or `openbao`")
    return problems


def _outside_list_problems(settings: Settings, env: Mapping[str, str]) -> list:
    source, key = settings.outside_list, settings.outside_list_key_file
    if not source and not key:
        return []
    if not source:
        return ["VEXA_CONNECTIONS_OUTSIDE_LIST_KEY_FILE is the key of VEXA_CONNECTIONS_OUTSIDE_LIST: set both"]
    problems = []
    if _env(env, "VEXA_CONNECTIONS_ROUTES") in ("bots", "own"):
        problems.append("VEXA_CONNECTIONS_OUTSIDE_LIST is for a broker that serves the brain")
    if _env(env, "VEXA_CONNECTIONS_PINS_FILE"):
        problems.append("VEXA_CONNECTIONS_OUTSIDE_LIST holds the connection pins: unset VEXA_CONNECTIONS_PINS_FILE")
    parsed = urlsplit(source)
    web = parsed.scheme == "https" and parsed.hostname and not (parsed.query or parsed.fragment or parsed.username or parsed.password)
    if not web and not source.startswith("/"):
        problems.append("VEXA_CONNECTIONS_OUTSIDE_LIST must be a folder's full path or an https:// address, with no credentials, query "
                        "or fragment")
    try:
        public_key(key or IMAGE_KEY)
    except (OSError, ValueError, UnsupportedAlgorithm):
        problems.append("VEXA_CONNECTIONS_OUTSIDE_LIST_KEY_FILE must name the list's Ed25519 public key (PEM); this image has none of its own")
    return problems


def _recap(env: Mapping[str, str]):
    """The settings of recaps and what is wrong with them. Switched on without a key is no reason to stop: the call says so."""
    problems, plain = [], Recap()
    switch = _env(env, "VEXA_CONNECTIONS_RECAP", "off")
    if switch not in ("on", "off"):
        problems.append("VEXA_CONNECTIONS_RECAP must be `on` or `off`")
    start, not_before = _env(env, "VEXA_CONNECTIONS_RECAP_NOT_BEFORE"), None
    if start:
        try:
            if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?Z", start):
                raise ValueError
            not_before = datetime.fromisoformat(start[:-1] + "+00:00").timestamp()
        except ValueError:
            problems.append("VEXA_CONNECTIONS_RECAP_NOT_BEFORE must be a UTC time such as 2030-01-31T09:00:00Z")
    region = _env(env, "VEXA_CONNECTIONS_RECAP_REGION", plain.region)
    if region not in RECAP_REGIONS:
        problems.append("VEXA_CONNECTIONS_RECAP_REGION must be one of " + ", ".join(RECAP_REGIONS))
    model = _env(env, "VEXA_CONNECTIONS_RECAP_MODEL", plain.model)
    if model not in RECAP_PRICES:
        problems.append("VEXA_CONNECTIONS_RECAP_MODEL must be one of " + ", ".join(RECAP_PRICES))
    effort = _env(env, "VEXA_CONNECTIONS_RECAP_EFFORT", plain.effort)
    if effort not in RECAP_EFFORTS:
        problems.append("VEXA_CONNECTIONS_RECAP_EFFORT must be one of " + ", ".join(RECAP_EFFORTS))
    numbers = {}
    for name, key, most in (("characters", "VEXA_CONNECTIONS_RECAP_CHARACTERS", 1_000_000),
                            ("tokens_out", "VEXA_CONNECTIONS_RECAP_TOKENS_OUT", 32_000),
                            ("tokens_person", "VEXA_CONNECTIONS_RECAP_TOKENS_PERSON", 10 ** 12),
                            ("tokens_all", "VEXA_CONNECTIONS_RECAP_TOKENS_ALL", 10 ** 12)):
        given = _env(env, key, str(getattr(plain, name)))
        if not re.fullmatch(r"[1-9][0-9]{0,12}", given) or int(given) > most:
            problems.append(f"{key} must be a whole number from 1 to {most}")
        else:
            numbers[name] = int(given)
    person, everyone = (numbers.get(k, getattr(plain, k)) for k in ("tokens_person", "tokens_all"))
    if 2 * person > everyone:                             # one person's day never empties the deployment's
        problems.append(f"VEXA_CONNECTIONS_RECAP_TOKENS_PERSON ({person}) must be at most half of VEXA_CONNECTIONS_RECAP_TOKENS_ALL ({everyone})")
    return Recap(on=switch == "on", not_before=not_before, region=region, effort=effort,
                 key_file=_env(env, "VEXA_CONNECTIONS_RECAP_KEY_FILE"), model=model, **numbers), problems


def _redirect_problems(settings: Settings) -> list:
    problems = []
    if settings.product_redirect:
        parsed = urlsplit(settings.product_redirect)
        if (parsed.scheme != "https" or not parsed.netloc or parsed.path != "/api/auth/callback/google"
                or parsed.query or parsed.fragment or parsed.username or parsed.password):
            problems.append("VEXA_CONNECTIONS_PRODUCT_REDIRECT must be https://<terminal>/api/auth/callback/google")
    if settings.public_origin:
        parsed = urlsplit(settings.public_origin)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query or parsed.fragment
                or parsed.username or parsed.password):
            problems.append("VEXA_CONNECTIONS_PUBLIC_ORIGIN must be https://<terminal public host>, with no path")
    return problems


def _oauth_allow(env: Mapping[str, str], clients: Mapping[str, tuple]):
    problems = []
    allow = {}
    if not _env(env, ALLOW_ENV):
        if _env(env, RETIRED_ENV):
            problems.append(f"{RETIRED_ENV} (oauth_pins.v1) is retired and {ALLOW_ENV} is not set: roll the image, "
                            f"{ALLOW_ENV} and its oauth_clients.v1 ConfigMap together")
        if clients:
            problems.append(f"an OAuth client pair is set ({', '.join(sorted(n.upper() for n in clients))}) and {ALLOW_ENV} is not: "
                            "with no oauth_clients.v1 file every consent and refresh would be refused")
    else:
        from .connections.catalog import load_oauth_clients  # noqa: PLC0415
        try:
            allow = load_oauth_clients(_env(env, ALLOW_ENV))
        except (OSError, ValueError) as e:
            problems.append(f"{ALLOW_ENV} must name an oauth_clients.v1 file ({e.__class__.__name__})")
    return allow, problems


def load(env: Optional[Mapping[str, str]] = None) -> Settings:
    env = os.environ if env is None else env
    settings = Settings(
        state_dir=Path(_env(env, "VEXA_CONNECTIONS_STATE_DIR", "/state")),
        key_files={
            "agent": _env(env, "VEXA_CONNECTIONS_AGENT_KEY_FILE"),
            "human": _env(env, "VEXA_CONNECTIONS_HUMAN_KEY_FILE"),
            "sensors": _env(env, "VEXA_CONNECTIONS_SENSORS_KEY_FILE"),
        },
        bots_key_file=_env(env, "VEXA_CONNECTIONS_BOTS_KEY_FILE"),
        git_key_file=_env(env, "VEXA_CONNECTIONS_GIT_KEY_FILE"),
        store=_env(env, "VEXA_CONNECTIONS_STORE", "local"),
        store_key_file=_env(env, "VEXA_CONNECTIONS_STORE_KEY_FILE"),
        openbao_addr=_env(env, "VEXA_CONNECTIONS_OPENBAO_ADDR"),
        openbao_token_file=_env(env, "VEXA_CONNECTIONS_OPENBAO_TOKEN_FILE"),
        openbao_mount=_env(env, "VEXA_CONNECTIONS_OPENBAO_MOUNT", "connections"),
        google_client_id=_env(env, "VEXA_CONNECTIONS_GOOGLE_CLIENT_ID"),
        google_client_secret=_env(env, "VEXA_CONNECTIONS_GOOGLE_CLIENT_SECRET"),
        product_redirect=_env(env, "VEXA_CONNECTIONS_PRODUCT_REDIRECT"),
        public_origin=_env(env, "VEXA_CONNECTIONS_PUBLIC_ORIGIN").rstrip("/"),
        identity_public_key_file=_env(env, "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE"),
        connections_collection=_env(env, "VEXA_CONNECTIONS_COLLECTION"),
        identity_pq_public_key_file=_env(env, "VEXA_GATEWAY_IDENTITY_PQ_PUBLIC_KEY_FILE"),
        outside_list=_env(env, "VEXA_CONNECTIONS_OUTSIDE_LIST"),
        outside_list_key_file=_env(env, "VEXA_CONNECTIONS_OUTSIDE_LIST_KEY_FILE"),
    )
    problems = []
    try:
        settings = replace(settings, pq_mode=pq_sig.mode_of(_env(env, "VEXA_PQ_MODE")))
    except ValueError as e:
        problems.append(str(e))
    if settings.pq_mode == "require" and not settings.identity_pq_public_key_file:
        problems.append("VEXA_PQ_MODE=require needs VEXA_GATEWAY_IDENTITY_PQ_PUBLIC_KEY_FILE")
    problems += _caller_problems(settings, _env(env, "VEXA_CONNECTIONS_ROUTES"))
    problems += _store_problems(settings)
    problems += _redirect_problems(settings)
    problems += _outside_list_problems(settings, env)
    clients, why = _clients(env)
    problems += why
    allow, more = _oauth_allow(env, clients)
    problems += more
    recap, more = _recap(env)
    problems += more
    livekit = _env(env, "VEXA_CONNECTIONS_LIVEKIT_SERVERS", "off")
    if livekit not in ("on", "off"):
        problems.append("VEXA_CONNECTIONS_LIVEKIT_SERVERS must be `on` or `off`")
    elif livekit == "on" and not settings.bots_key_file:
        problems.append("VEXA_CONNECTIONS_LIVEKIT_SERVERS=on needs VEXA_CONNECTIONS_BOTS_KEY_FILE")
    settings = replace(settings, livekit_servers=livekit == "on")
    settings = replace(settings, oauth_allow=allow, oauth_clients=clients, recap=recap)
    if settings.connections_collection and not re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", settings.connections_collection):
        problems.append("VEXA_CONNECTIONS_COLLECTION must be the Collection's node id (a lower-case uuid)")
    inside = _env(env, "VEXA_CONNECTIONS_INTERNAL_GATEWAY")
    if inside:
        try:
            settings = replace(settings, internal_gateway=parse_gateway(inside))
        except ValueError:
            problems.append("VEXA_CONNECTIONS_INTERNAL_GATEWAY must be http(s)://<name>[:<port>], with nothing after it, and the name of no "
                            "address, localhost or metadata service")
    # the declaration whose hosts narrow a calendar change's links (link_hosts.py reads it; here only its shape stops a boot)
    which = _env(env, "VEXA_CONNECTIONS_LINK_HOSTS_DECLARATION")
    if which and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}/[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", which):
        problems.append("VEXA_CONNECTIONS_LINK_HOSTS_DECLARATION must be <record key>/<declares key>")
    if problems:
        raise ConfigError("credential-broker refuses to boot: " + "; ".join(problems))
    return settings


def _clients(env: Mapping[str, str]):
    """{client name: (id, secret file)} from every CLIENT_ENV pair set, and what is wrong with them (an id with no secret file, or
    the other way round)"""
    rx = [re.compile(re.escape(k).replace(re.escape("<NAME>"), "([A-Z][A-Z0-9_]{0,31})")) for k in CLIENT_ENV]
    ids: dict[str, str] = {}
    files: dict[str, str] = {}
    for k in env:
        for want, got in zip(rx, (ids, files), strict=False):
            m = want.fullmatch(k)
            if m and _env(env, k):
                got[m.group(1).lower()] = _env(env, k)
    why = [f"{CLIENT_ENV[0]} and {CLIENT_ENV[1]} are set together, for {n.upper()}" for n in sorted(set(ids) ^ set(files))]
    return {n: (ids[n], files[n]) for n in set(ids) & set(files)}, why


def oauth_client(settings: Settings, name: str) -> Optional[dict]:
    """The deployment's pair for the client a Connection's `oauth2` names, the secret read from its file on every use; None when
    this deployment has none, or its file cannot be read."""
    pair = settings.oauth_clients.get(name)
    if pair is None:
        return None
    try:
        secret = Path(pair[1]).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return {"client_id": pair[0], "client_secret": secret} if secret else None


def google_client(settings: Settings) -> Optional[dict]:
    """The operator's application of brain_gmail.py and sign_in.py, or None when this deployment has none."""
    if settings.google_client_id and settings.google_client_secret:
        return {"client_id": settings.google_client_id, "client_secret": settings.google_client_secret}
    return None
