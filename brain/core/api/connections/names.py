"""The forms of a connection's, a press's and a call's name, and of an id in a path."""

import re

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
NAME = r"[a-z][a-z0-9-]{0,31}"        # a declared press's name (connect:<name>)
CONNECTION = r"[a-z0-9][a-z0-9_.-]{0,63}"   # broker.v1's connection name


# ---- the door for a named Connection -------------------------------------------------------------
# POST /api/connections/<connection>         {call, args?, node?, press?}        one broker.v1 request
# POST /api/connections/<connection>/stream  {call, args?, node, after?}         one held feed for readers
# The browser's own session only, an allow-list or an open Person's, never a token; a write from this site's own Origin.
# Without `node` the caller is the owner and the request goes under their own Grant. With it, the node must be one the caller may
# see, of the kind the settings name, written (its current revision) by a member of the group the settings name; its owner is the
# Person whose account group holds change on the Collection the node's writer filed it in, and whose one service user record
# (calls.bound_user: found by its `about` link, written by the identity first_grant names) names the node's user id. A reader makes only
# the calls the settings name as a reader's, and each is bound to that one node: its args are taken from the node's own body by the
# settings' binding {arg: field}, never from the reader; a reader who sends any other arg or value is refused. A call that binds nothing
# (a list over all the owner has) is never a reader's. Whatever fails answers "not found" and sends nothing to the broker. The owner's
# Grant is found and checked by broker.door_grant.
DOOR_CALL = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
