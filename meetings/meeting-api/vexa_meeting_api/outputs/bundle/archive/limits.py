"""The caps on an archive, checked before and while it is read."""
from __future__ import annotations

# Refused, never truncated: a partial import is a meeting with holes nobody can see.
MAX_BUNDLE_BYTES = 512 * 1024 * 1024          # the archive as uploaded
MAX_ENTRIES = 2001                             # manifest + 2000 listed files
MAX_TOTAL_UNCOMPRESSED = 1024 * 1024 * 1024    # every entry, inflated
MAX_JSON_PART_BYTES = 32 * 1024 * 1024         # meeting / transcript / annotations / manifest
MAX_WORKSPACE_FILE_BYTES = 16 * 1024 * 1024
MAX_NOTES_PAGE_BYTES = 1024 * 1024             # notes.md, the meeting's page (UTF-8 markdown)
MAX_PARTS_BYTES = 256 * 1024 * 1024            # the parts archive as handed to an export
MAX_INFLATION_RATIO = 200                      # deflated entries over 1 MiB
RATIO_FLOOR = 1024 * 1024
MAX_CONCURRENT_INTAKES = 2                     # archives one process reads at once
SPOOL_IN_MEMORY_BYTES = 1024 * 1024            # an upload past this lands on disk
