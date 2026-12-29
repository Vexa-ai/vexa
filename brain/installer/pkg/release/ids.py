"""The id a record has in a brain, worked out from the names it is written in and its key, and the text of a part with ids in place.

The brain does this itself when it writes a release. It is done here for the outside list (../outside_list.py), which holds the hashes of
bodies as the brain keeps them; for the stand-in brain; and to name the records of a request that are not in the brain yet (send/names.py).
"""
import hashlib
import json
import re
import uuid

EVERYONE = "00000000-0000-0000-0000-000000000001"          # "all": the same id in every brain
NAMESPACE = "4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12"
NAME = re.compile(r"@space\{([^|}]+)\|([^}]+)\}|@seed\{([^}]+)\}|@seed:([A-Za-z0-9_:/.\-]+)|@identity:([A-Za-z0-9_:/.\-]+)")


def key_id(caller, key):
    """The id of the record at a key in a person's own names (core_key_id)"""
    return made_from("%s:%s:%s" % (NAMESPACE, uuid.UUID(caller), key))


def space_key_id(group, key):
    """The id of the record at a key in a group's names (core_space_key_id)"""
    return made_from("%s:space:%s:%s" % (NAMESPACE, uuid.UUID(group), key))


def keeper_id(group):
    """Whose the records are that a release leaves at a group (core_keeper_id)"""
    return made_from("%s:keeper:%s" % (NAMESPACE, uuid.UUID(group)))


def made_from(text):
    digest = bytearray(hashlib.sha256(text.encode()).digest()[:16])
    digest[6] = (digest[6] & 15) | 128
    digest[8] = (digest[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(digest)))


def with_ids(text, own):
    """The text with an id wherever a name stood. `own` answers the id at a key in the names of whoever installs"""
    def an_id(match):
        group, inside, braced, plain, anchor = match.groups()
        if group:
            return space_key_id(own(group), inside)
        return own("automation-identity:" + own(anchor)) if anchor else own(braced or plain)
    return NAME.sub(an_id, text)


def digest(body):
    """the sha256 a pin holds of a body: the broker's own rule (service_key.digest); broker/tests recomputes the same pins with that one"""
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
