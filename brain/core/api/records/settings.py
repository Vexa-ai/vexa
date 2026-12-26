"""The settings the operator's packages declare, read once and kept until they change."""

import psycopg
import re
import time

from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

PANEL_ORIGIN = ""  # the panel's origin, set at start (server/app.py)

# What brain-api serves and how a new account starts are read only from the declarations a Setup landed on "all" carries
# (core_declarations()), never from a node a package wrote at a fixed key. Nothing declared: every served path 404s, a new account gets
# nothing, no sensor is forwarded (fails closed). Kept in this process DECL_TTL_S at most, and dropped when the change listener names
# "all" (a landing there) or anything (a lost tick).
DECL_TTL_S = 5.0
_DECL = [{}, 0.0]
SETTING_TTL_S = 5.0
WRITE_CLASSES = ("automation", "task", "elevated", "connector", "open", "plain")  # request/context.py session_class's answers; core_write_enforce_off's list
_SETTINGS = [{}, 0.0, {}]   # in effect, read at, the defaults
_DEPLOYS = [None, 0.0]     # the deploy's broker while the database allows it, read at


def declared():
    """{key: value} of every declaration landed on "all" (core_declarations()); {} on a database without it"""
    if time.monotonic() - _DECL[1] < DECL_TTL_S: return _DECL[0]
    try:
        with transaction.tx(transaction.ALL) as c:
            if not c.execute("SELECT to_regprocedure('core_declarations()') IS NOT NULL").fetchone()[0]: d = {}
            else: d = {k: v for k, v in c.execute("SELECT key, value FROM core_declarations()").fetchall()}
    except psycopg.Error as exc: raise errors.Fail(503, "busy, retry") from exc
    _DECL[0], _DECL[1] = d, time.monotonic()
    return d


def core_settings(defaults=False):
    """{key: value} of every core setting (core_settings()): the value an operator set, or its default (code,
    core_setting_defaults()) when none is set. Changed only by the operator through core_setting_set (POST /v1/setting), in effect
    within SETTING_TTL_S; {} on a database without it. defaults: the coded defaults"""
    if time.monotonic() - _SETTINGS[1] >= SETTING_TTL_S:
        try:
            with transaction.tx(transaction.ALL) as c:
                has = c.execute("SELECT to_regprocedure('core_settings()') IS NOT NULL").fetchone()[0]
                rows = c.execute("SELECT key, coalesce(value, fallback), fallback FROM core_settings()").fetchall() if has else []
        except psycopg.Error as exc: raise errors.Fail(503, "busy, retry") from exc
        _SETTINGS[0], _SETTINGS[2], _SETTINGS[1] = ({k: v for k, v, _ in rows if v is not None}, {k: d for k, _, d in rows if d is not None},
                                                    time.monotonic())
    return _SETTINGS[2] if defaults else _SETTINGS[0]


UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def deploys_broker():
    """the broker identity the deploy names (BRAIN_BROKER_IDENTITY), or None when it names none, when the database refuses it
    (core_broker_ok: it would hold an operator's rights) or when it is no uuid. Kept SETTING_TTL_S; whoever acts on it asks again. When
    that could not be asked now (errors.passes) it raises (503) and keeps nothing: a busy database is not a refused broker. Any other
    error refuses it, as it would at every try"""
    b = context.BROKER_IDENTITY_ENV
    if b is None: return None
    if time.monotonic() - _DEPLOYS[1] >= SETTING_TTL_S:
        try:
            ok = UUID.fullmatch(b.lower()) is not None
            if ok:
                with transaction.tx(transaction.ALL) as c: ok = c.execute("SELECT core_broker_ok(%s::uuid)", (b,)).fetchone()[0] is True
        except psycopg.Error as exc:
            if errors.passes(exc): raise errors.Fail(503, "busy, retry") from exc
            ok = False
        _DEPLOYS[0], _DEPLOYS[1] = b if ok else None, time.monotonic()
    return _DEPLOYS[0]


def core_setting(key):
    """one core setting (worker_on, broker_identity, own_hosts, operator_email, runs_keep_days, write_rules_enforce), its default
    when unset; None when there is none.
    broker_identity unset: the deploy's (deploys_broker); the setting overrides it, and every reader checks what it gets with core_broker_ok"""
    v = core_settings().get(key)
    if key == "broker_identity" and v is None: return deploys_broker()
    return v


def seed():
    """the web entry points brain-api serves, from the declarations: shell {path: id} (web.shell),
    paths {path: id} (web.path:<path>), routes {"METHOD path": entry} (web.route:<METHOD path>); a missing one reads as None or {}"""
    d = declared()
    sh = d.get("web.shell")
    return {"shell": sh if isinstance(sh, dict) else None,
            "paths": {k[9:]: v for k, v in d.items() if k.startswith("web.path:") and isinstance(v, str)},
            "routes": {k[10:]: v for k, v in d.items() if k.startswith("web.route:") and isinstance(v, dict)}}
