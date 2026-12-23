"""Where things lie, for a test that reads a file: the test itself may sit in any folder."""
from __future__ import annotations

from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
PACKAGE = SERVICE / "vexa_meeting_api"
MEETINGS = SERVICE.parent
REPO = MEETINGS.parent
FIXTURES = SERVICE / "doubles" / "fixtures"


def source_files() -> list[Path]:
    """Every Python file of the package that ships, without the tests that sit in it."""
    return sorted(p for p in PACKAGE.rglob("*.py") if "tests" not in p.relative_to(PACKAGE).parts)
