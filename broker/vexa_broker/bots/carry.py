"""Move every bot account from one broker's state to another's, each with its own store key.

    python -m vexa_broker.bots.carry --from-state DIR --from-key FILE --to-state DIR --to-key FILE [--replace]

Needed only when two brokers become one or one becomes two: a broker that keeps its state directory and store key reads its
accounts as they are. Both brokers are stopped while it runs. The source is only read. A target that already holds accounts is
refused, unless `--replace` says the source is the newer one: then the target ends with exactly the source's accounts, which is
also the way back. A source without accounts is refused, so a wrong directory empties nothing, and so is a store key that did
not write what the target holds. The index is written after the profiles, so a run that stops halfway lists no account it did not
carry; run again, it ends the work, and no profile stays that no account names.
Nothing but counts is printed. Both stores are the local encrypted one; brokers on one OpenBao mount share it already.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from ..store import LocalEncryptedStore, StoreUnavailable, load_store_key
from .accounts import INDEX, record_path
from .defaults import RECORD as DEFAULTS

#: the folder every account's profile lies in
FOLDER = record_path("x").rsplit("/", 1)[0]


def accounts(store) -> dict:
    index = store.get(INDEX)
    return dict((index.data.get("accounts") or {}) if index else {})


def carry(source, target, *, replace: bool = False) -> dict:
    """{"carried": accounts copied, "removed": profiles the target alone held}; every record is read back before the index names it."""
    if not target.opens_what_it_holds():
        raise ValueError("the target holds records written with another store key; nothing was written")
    ours, theirs = accounts(source), accounts(target)
    if not ours:
        raise ValueError("the source holds no bot accounts; nothing was written")
    if theirs and not replace:
        raise ValueError(f"the target already holds {len(theirs)} bot account(s); --replace makes it hold the source's instead")
    profiles = {}
    for account_id in ours:
        profiles[account_id] = source.get(record_path(account_id))
        if profiles[account_id] is None:
            raise ValueError("the source's index names an account whose profile its store does not hold; nothing was written")
    for account_id, record in profiles.items():
        target.put(record_path(account_id), record.data)
        if target.get(record_path(account_id)).data != record.data:
            raise ValueError("a carried profile did not read back; the target's index is unchanged")
    defaults = source.get(DEFAULTS)
    if defaults is not None or target.get(DEFAULTS) is not None:
        target.put(DEFAULTS, defaults.data if defaults else {"defaults": {}})
    target.put(INDEX, {"accounts": ours})
    gone = set(target.paths(FOLDER)) - {record_path(account_id) for account_id in ours}
    for path in sorted(gone):
        target.delete(path)
    return {"carried": len(ours), "removed": len(gone)}


def open_store(state: str, key: str, *, must_exist: bool) -> LocalEncryptedStore:
    path = Path(state) / "secrets.sqlite"
    if must_exist and not path.is_file():
        raise ValueError(f"no broker state in {state}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return LocalEncryptedStore(path, load_store_key(key))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m vexa_broker.bots.carry", description=(__doc__ or "").split("\n")[0])
    for name in ("from-state", "from-key", "to-state", "to-key"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--replace", action="store_true")
    a = p.parse_args(argv)
    os.umask(0o077)
    try:
        done = carry(open_store(a.from_state, a.from_key, must_exist=True), open_store(a.to_state, a.to_key, must_exist=False),
                     replace=a.replace)
    except (ValueError, StoreUnavailable) as e:
        why = f"a store refused ({e.kind})" if isinstance(e, StoreUnavailable) else str(e)
        print(f"not carried: {why}", file=sys.stderr)
        return 1
    print(f"{done['carried']} bot account(s) carried and read back, {done['removed']} removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
