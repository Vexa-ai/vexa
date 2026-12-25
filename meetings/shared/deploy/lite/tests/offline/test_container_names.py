"""`make up` finds each sidecar by its exact name: docker's name filter matches any part of a name, so
another container whose name only contains the sidecar's (vexa-lite-postgres-old) would be taken for it."""
from __future__ import annotations

import re
from pathlib import Path

MAKEFILE = (Path(__file__).resolve().parents[2] / "Makefile").read_text()


def test_every_container_lookup_is_anchored_to_the_whole_name():
    lookups = re.findall(r"docker ps [^|;]*?-f name=(\S+)", MAKEFILE)
    assert lookups, "the Makefile looks its sidecars up by name"
    for name in lookups:
        assert re.fullmatch(r"\^\$\(\w+\)\$\$", name), name
