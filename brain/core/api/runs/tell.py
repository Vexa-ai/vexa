"""Something of the Worker itself went wrong, and the Keepers of the Brain must hear of it.

That an Automation failed is not told here: its run says so.
"""

from core.api.request.forms import THE_WORKER
from core.api.request.transaction import as_caller


def tell_failed(what, count=None, names=None):
    """The Fact `trouble` on «all». The database writes it once a day at most for each `what`, so whoever finds it again just says so again.

    what: `changes_lost`, the Worker stood still for longer than changes are kept, so some Automations did not begin; or `erase_failed`, so many
    Accounts could not be erased; or `key_open`, these are still open at a service though their person is erased; or `disk_low`, so many percent
    of the disk of the database are free; or `erase_waits`, the day of so many has come, and a Group of theirs has no other Keeper. Nobody is named."""
    with as_caller(THE_WORKER) as base: base.execute("SELECT core_tell_trouble(%s, %s, %s)", (what, count, names))
