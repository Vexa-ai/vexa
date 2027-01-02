"""How much room is left on the disk of a database? PostgreSQL does not say it. So whoever puts the server up tells the server itself how large its disk is: `brain.disk`, in the one
place where that is written already."""
import os
import re

ASKED = "SELECT current_setting('brain.disk', true), pg_database_size(current_database()) + pg_size_bytes(current_setting('max_wal_size'))"      # with the most its own log grows to
FEWEST = 15         # percent. Below that somebody makes room, while there still is some
UNITS = {"Mi": 2 ** 20, "Gi": 2 ** 30, "Ti": 2 ** 40}


def percent_free(disk: str | None, taken: int) -> int | None:
    """What ASKED gave. disk: `10Gi`, and then what else stands on it is not counted; or `/`, where whoever asks stands on the same disk. None: nobody said it so that it can be read."""
    if disk and disk.startswith("/"):
        there = os.statvfs(disk)
        return 100 * there.f_bavail // (there.f_blocks - there.f_bfree + there.f_bavail)
    told = re.fullmatch(r"([1-9][0-9]*)(Mi|Gi|Ti)", disk or "")
    if not told: return None
    size = int(told[1]) * UNITS[told[2]]
    return max(0, 100 * (size - taken) // size)
