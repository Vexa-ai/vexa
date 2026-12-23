"""The Lite image's own files, read as text in one place."""
from __future__ import annotations

import re
import textwrap
from pathlib import Path

LITE = Path(__file__).resolve().parents[2]
ROOT = LITE.parents[3]


def entrypoint() -> str:
    """The whole start as one script: entrypoint.sh with each step it calls replaced by the step's body
    from boot/, so a check reads the lines in the order they run."""
    steps: dict[str, str] = {}
    for part in sorted((LITE / "boot").glob("*.sh")):
        for name, body in re.findall(r"^(\w+)\(\) \{\n(.*?)^\}$", part.read_text(), flags=re.S | re.M):
            assert name not in steps, f"two steps are called {name}"
            steps[name] = textwrap.dedent(body)
    called = []

    def body_of(line: re.Match) -> str:
        called.append(line.group(1))
        return steps[line.group(1)]

    script = re.sub(rf"^({'|'.join(steps)})\b[^\n]*\n", body_of, (LITE / "entrypoint.sh").read_text(), flags=re.M)
    assert sorted(called) == sorted(steps), "each step of boot/ runs once"
    return script
