"""A caller of its own: the connection, Git and mail routes of a deployment whose own service signs the calls (README.md)."""
from ..broker import Broker as Core
from ..bots import accounts, defaults, livekit
from ..google import routes_sensors
from . import providers, routes_git, routes_mail, routes_setup, routes_use
from .broker import Broker

#: Roles whose calls a person stands behind; they keep no default credentials.
PERSON_ROLES = frozenset({"agent", "human"})

__all__ = ["Broker", "mount"]


def mount(app, b: Core) -> None:
    """Every route of the deployment `own` but the probes. The Git and mail hand-outs are mounted only when their key is given; on the
    others a role without a key file is refused as unsigned."""
    if not isinstance(b, Broker):
        raise ValueError("the deployment `own` is served by own_caller.Broker, which holds its role keys")
    app.include_router(routes_setup.build(b))
    app.include_router(routes_use.build(b))
    app.include_router(routes_sensors.build(b, lambda value, cursor: providers.calendar_changes(value, cursor)))
    app.include_router(accounts.build(b))
    app.include_router(defaults.build(b, frozenset(b.key_files()) - PERSON_ROLES))
    app.include_router(livekit.build(b))
    if b.settings.git_key_file:
        app.include_router(routes_git.build(b))
    if b.settings.key_files.get("sensors"):
        app.include_router(routes_mail.build(b))
