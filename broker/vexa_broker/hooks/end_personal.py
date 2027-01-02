"""Ends every address for events that a person switched on without a Connection. A brain of today makes one only for a Connection, so nobody reads what comes to these.

    python -m vexa_broker.hooks.end_personal      # beside the running broker, with its settings; again, it goes on with what is left

One that the deployment names in VEXA_BROKER_HOOK_FACTS stays. It prints how many ended, and never whose."""
from __future__ import annotations

import os

from .facts import ENV, parse
from .receive import end_hook


def end_personal(b, named) -> int:
    rows = [row for row in b.sql("SELECT * FROM hooks WHERE connection='' AND revoked=0", rows=True) if row["id"] not in named]
    for row in rows:
        end_hook(b, {"actor": row["actor"], "session": "", "role": "broker"}, row)
    return len(rows)


def main() -> None:
    from ..broker import Broker
    from ..main import build_store
    from ..settings import load
    os.umask(0o077)
    settings, named = load(os.environ), (os.environ.get(ENV) or "").strip()
    print("addresses for events that ended", end_personal(Broker(settings, build_store(settings)), parse(named) if named else {}))


if __name__ == "__main__":
    main()
