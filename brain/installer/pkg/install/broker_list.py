"""The broker's list: the sums of the automations and mappings whose calls the broker runs, as connection_pins.v1.json holds them.
An install checks what it writes against it; release/outside_list.py brings the list up to the packages."""
import json

from pkg.read import Refused
from pkg.release import digest, ids
from pkg import list_path


def refuse_off_the_broker_list(changes):
    """The broker runs an automation's call only while its sum, and its mapping's, are the ones on the broker's list. Where that list
    stands beside the installer, an automation or a mapping on it that would be written with another sum stops the install before
    anything is written: the broker would refuse its calls from the moment it lands."""
    path = list_path()
    if path is None:
        return
    with open(path, encoding="utf-8") as f:
        file = json.load(f)
    listed = sums_listed(file)
    if not listed:
        return
    if not file.get("installer"):
        raise Refused("the broker's list %s pins callers and names no installer, so whose records they are cannot be worked out" % path)
    own = lambda key: ids.key_id(file["installer"], key)
    off = []
    for change in changes:
        for record in change.records:
            key = ids.with_ids(record["key"], own)
            at = ids.space_key_id(own(record["space"]), key) if record.get("space") else own(key)
            if at in listed and digest(json.loads(ids.with_ids(json.dumps(record["body"]), own))) != listed[at][1]:
                off.append("%s: %s %s" % (change.package, listed[at][0], record["key"]))
    if off:                                                 # every one at once, so the list is mended in one change
        raise Refused("on the broker's list with another sum; the broker's list must hold the new sums first:\n  " + "\n  ".join(off))


def sums_listed(file):
    """{record id: (what it is, the sum the broker's list holds)} of every automation and mapping a service pin names"""
    out = {}
    for name, pin in (file.get("connections") or {}).items():
        for automation, caller in ((pin.get("service") or {}).get("callers") or {}).items():
            out[automation] = ("the automation calling %s" % name, caller["sha256"])
            out[caller["mapping"]] = ("the mapping of %s" % name, caller["mapping_sha256"])
    return out

