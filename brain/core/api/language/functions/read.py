"""What stands somewhere: at a path, under a name, in a Setting."""

from core.api.language.functions import ANYTHING, GIVEN_NAME, NOTHING, PATH, SETTING, Operation


def at(path, inside):
    """What stands at a path of names with dots; NOTHING when there is no such place."""
    for name in path.split("."):
        if not isinstance(inside, dict) or name not in inside: return NOTHING
        inside = inside[name]
    return inside


OPERATIONS = {
    "get": Operation(lambda work, path: at(path, work.reads), (PATH,), ANYTHING, itself=True),
    "field": Operation(lambda value, path: at(path, value), (ANYTHING, PATH), ANYTHING),
    "var": Operation(lambda work, name: work.names.get(name, NOTHING), (GIVEN_NAME,), ANYTHING, itself=True),
    "setting": Operation(lambda work, name: work.settings.get(name, NOTHING), (SETTING,), ANYTHING, itself=True),
}
