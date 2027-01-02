"""The Tools that are always there, in words: what each says of itself and what it asks for. What they do stands in general.py."""


def offered(asks_first=False):
    """All of them, in the form of tools_for. asks_first: of the job of this session. Then `write` waits for a yes, as
    `change_setting` always does; of `call_tool` the Tool that is meant says it."""
    return [{"name": name, "text": text, "inputs": inputs, "reads": name not in WRITES, "confirm": name == "change_setting" or asks_first and name == "write",
             "needs_open_rev": False}
            for name, (text, inputs) in TOOLS.items()]


ID = {"type": "string", "description": "the id of a Node"}
LINK = {"type": "string", "description": "a kind of link, by its name"}
WAY = {"type": "string", "enum": ["out", "in"], "description": "out: from this Node; in: to it"}
WHERE = {"type": "object", "description": 'a condition, such as {"op": "eq", "args": [{"op": "get", "args": ["record.state"]}, "open"]}'}
_ONE_WAY = {"type": "object", "required": ["to", "steps"], "additionalProperties": False, "properties": {
    "to": {"type": "array", "items": ID, "minItems": 1, "maxItems": 20},
    "steps": {"type": "array", "minItems": 1, "maxItems": 3, "items": {
        "type": "object", "required": ["kind"], "additionalProperties": False,
        "properties": {"kind": LINK, "way": WAY, "upto": {"type": "integer", "minimum": 1, "maximum": 5}}}}}}
LINKED = {"type": "array", "minItems": 1, "maxItems": 3, "description":
          'only what is linked so, by every one of these ways, said from the Node that is found: what was made by a team that is part of one of two others is '
          '[{"to": [id, id], "steps": [{"kind": "made_by"}, {"kind": "part_of", "upto": 5}]}]. `way`: out when left out; `upto`: the same link so many times at the most. '
          'Where one of several ways is enough: {"any": [way, way]} in place of a way',
          "items": {"anyOf": [_ONE_WAY, {"type": "object", "required": ["any"], "additionalProperties": False, "properties": {
              "any": {"type": "array", "items": _ONE_WAY, "minItems": 1, "maxItems": 3}}}]}}
# The numbers below are never more than the doors themselves take, which judge them again: said here, a model does not ask for more in vain.
FIELDS = {"type": "array", "items": {"type": "string"}, "maxItems": 100, "description": "only these fields of the text. At a job, left out in a list: what each is called; open what you need"}
AFTER = {"type": "string", "description": "`next` of the last answer, to go on from there"}
AT = {"type": "string", "description": "for whom: the id of a Group, or `all` for the whole Brain. Left out: for your person"}
REQUEST = {"type": "string", "description": "a number of your own, 8 to 128 signs: the same call twice is then done once"}

OPEN_REV = {"type": "integer", "minimum": 1, "description": "the `rev` of the open Node as you read it. Needed when the Tool changes that Node"}


def _asks(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


NO_INPUTS = _asks({})

# name: (what it says of itself, what it asks for)
TOOLS = {
    "whoami": ("Who I am: my Account, my Groups (for_work: false: no team, only the Keepers of another, one of a Package, or my own) "
               "and what I keep, what is open and which job I have. Outside a job also what waits for me.", NO_INPUTS),
    "open": ("Opens a Node, by its id or its name: its text, what happened to it, its links and Rights. The Tools for it are then offered.", _asks({
        "node": {"type": "string", "minLength": 1, "description": "its id, its name, or its address in this Brain, as a person pasted it to you"},
        "within": {"type": "string", "description": "the id of the Group whose name it is. Without it: mine first, then those of my Groups"}}, ["node"])),
    "open_many": ("Reads several Nodes at once. `missing`: not there, or not for you to see. `unread`: did not fit, ask again for these.", _asks({
        "nodes": {"type": "array", "items": ID, "minItems": 1, "maxItems": 50}, "fields": FIELDS}, ["nodes"])),
    "read_on": ("One field of a Node, part by part, when `left_out` says that its text is too long for an answer. While there is `next`, call again with it as "
                "`from`. When `rev` is no longer the same, the text was changed: begin anew.", _asks({
        "node": ID, "field": {"type": "string", "description": "its name, as `left_out` gives it under `fields`"},
        "from": {"type": "integer", "minimum": 0, "description": "`next` of the last answer. Left out: from the beginning"}}, ["node", "field"])),
    "read_revision": ("The text of a Node as it was at an earlier version. Who may only see the Node is not given it.", _asks({
        "node": ID, "rev": {"type": "integer", "minimum": 1}}, ["node", "rev"])),
    "find": ("Finds Nodes by all that is given: a Kind, words, a condition, a Collection, whose Right, what it is linked to. The newest first.", _asks({
        "kind": {"type": "string"}, "words": {"type": "string", "maxLength": 1000}, "where": WHERE,
        "in": {"type": "string", "description": "the id of a Group or a Collection"},
        "right_of": {"type": "string", "description": "the id of an Account or a Group that has a Right on it, or `me`"},
        "linked": LINKED,
        "order": {"type": "string", "description": "new, changed or record.<field>; with - in front the other way round"},
        "ended": {"type": "boolean", "description": "those that ended too"}, "fields": FIELDS, "after": AFTER,
        "most": {"type": "integer", "minimum": 1, "maximum": 1000}})),
    "walk": ("From a Node along one kind of link, up to five steps, through Nodes you see.", _asks({
        "node": ID, "kind": LINK, "way": WAY, "depth": {"type": "integer", "minimum": 1, "maximum": 5}, "after": AFTER,
        "most": {"type": "integer", "minimum": 1, "maximum": 500}}, ["node", "kind"])),
    "count": ("Counts the Nodes that `find` would find, and adds up a number that stands in them: in all, by the values of a field, by time.", _asks({
        "where": {"type": "object", "description": "what to count: {kind, words, where, within, linked}, as in find; within is what `in` is there"},
        "by": {"type": "array", "items": {"type": "string"}, "maxItems": 2, "description": "record.<field>: a number for each value"},
        "bucket": {"type": "object", "description": "a number for each stretch of time: {time: record.<field>, every, from, to}"},
        "of": {"type": "string", "description": "record.<field>: the numbers in it are added up, too"}}, ["where"])),
    "changes": ("What is new on these Nodes, or on all you see, the oldest first. Without `after` it begins now.", _asks({
        "nodes": {"type": "array", "items": ID, "maxItems": 1000}, "after": {"type": "string", "description": "`place` of the last answer"},
        "wait": {"type": "integer", "minimum": 0, "maximum": 25, "description": "so many seconds, when there is nothing yet"}})),
    "get_file": ("The bytes of a file, in base64. One that is too big is refused with the address to load it from.", _asks({"node": ID}, ["node"])),
    "settings": ("The Settings, those my person may see: value, usual value, bounds, what each means, what a change risks, and who set it. `unread`: did not fit, "
                 "ask for these by `key`.", _asks({"at": AT, "key": {"type": "string", "description": "only this one"}})),
    "change_setting": ("Changes one Setting. The person says yes first, "
                       "on the page in `confirm`: give them that address, and call again with the same `request` to hear what became of it.", _asks({
        "key": {"type": "string", "description": "its key, as `settings` gives it"}, "value": {"description": "the new value, whole; null where none means no limit"},
        "take_back": {"type": "boolean", "description": "in place of a value: what holds above it, or the usual value, holds again"},
        "at": AT, "for": {"type": "string", "description": "of a limit: for this one alone, the id of an Account or a Group that is in the Group `at`"},
        "request": REQUEST}, ["key"])),
    "write": ("Writes several things at once, all or nothing. A Tool made for it is better, where there is one: it knows the right form.", _asks({
        "ops": {"type": "array", "minItems": 1, "maxItems": 1000, "items": {"type": "object"}, "description":
                "each {op, ...}: make, edit, link, unlink, add_fact, end, bring_back and others. `as` names a new Node, `$name` stands for it later"},
        "request": REQUEST, "try_only": {"type": "boolean", "description": "only look what would come of it"}}, ["ops"])),
    "call_tool": ("Calls a Tool of a Package by its name or its id, when it fits but is not in the list you have.", _asks({
        "name": {"type": "string"}, "inputs": {"type": "object"}, "request": REQUEST, "open_rev": OPEN_REV}, ["name"])),
}
WRITES = ("change_setting", "write", "call_tool")
