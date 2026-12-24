"""Sources a test made itself, put in force on the stand-in brain (doubles/releases.py) as the command puts folders in force."""
import contextlib
import os
import tempfile

import where  # noqa: F401  (makes `import pkg` work)
from doubles.releases import StandInBrain
from pkg import install, release, send
from pkg.read import from_disk

DISK = from_disk(where.FULL, where.SAMPLES)


def brain_with(*names, sources=DISK):
    """A stand-in brain with these packages in force"""
    brain = StandInBrain()
    if names:
        put(brain, sources, *names)
    return brain


def look(brain, sources, *names):
    """(the changes asked for, the brain's answer), with nothing written"""
    with folder_of(sources, names) as folder:
        changes = install.changes_for("install", list(names), brain, [folder])
    return changes, send.look(brain, changes)


def put(brain, sources, *names):
    """The answer of a look that nothing stood in the way of, once it is written"""
    changes, answer = look(brain, sources, *names)
    assert not answer.in_the_way, answer.in_the_way
    send.write(brain, changes, answer.digest)
    return answer


def records(sources, name):
    """{key: record} of one package's release, as it is sent"""
    return {one["key"]: one for one in release.records_of(release.compile_package(sources, name))}


def changed(answer):
    """{key: new, changed or gone}"""
    return {one["key"]: one["change"] for one in answer.changes}


@contextlib.contextmanager
def folder_of(sources, names):
    """The packages written to a folder: those named, and every one that stands beside them"""
    with tempfile.TemporaryDirectory() as folder:
        beside = sources.names() if hasattr(sources, "names") else ()
        for name in sorted({*DISK.names(), *beside, *names}):
            for path, content in (sources(name) or DISK(name) or {}).items():
                full = os.path.join(folder, name, path)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as f:
                    f.write(content.encode() if isinstance(content, str) else content)
        yield folder
