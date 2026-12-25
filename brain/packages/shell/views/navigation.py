from pkg import Entry


# The Shell's own sidebar entries: shown wherever the Shell is available, the counts the core keeps and the person's settings
class Waiting(Entry):
    """What waits on the person, across all their groups."""
    label = "Waiting"
    reads = "waiting"
    icon = "waiting"
    fixed = True
    under = "spaces"


class Shared(Entry):
    """What is shared with them that none of their groups sees; listed while not empty."""
    label = "Shared"
    reads = "shared"
    icon = "shared"
    fixed = True
    under = "spaces"
    hide_empty = True


class Settings(Entry):
    """The person's own settings, at the end."""
    label = "Settings"
    reads = "settings"
    icon = "settings"
    fixed = True
    last = True
