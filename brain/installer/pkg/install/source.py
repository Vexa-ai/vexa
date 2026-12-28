"""Which files a release was made from: the commit, what differed from it, and which installer made it.

The brain keeps this beside the release, so anyone can find the lines a record came from. Whether the installer itself was edited is
asked once a run (installer()): an edited one may look, and writes nothing.
"""
import collections
import functools
import hashlib
import os
import subprocess
import threading

from pkg.install import released_copy
from pkg import INSTALLER
from pkg.read import Refused, files as read_files

from . import boundary

Installer = collections.namedtuple("Installer", "made_by edited")      # made_by: its commit or build; edited: why it differs, or None
ONCE = threading.Lock()                                                 # the packages' threads ask together, and one of them checks


def source_of(folder) -> dict:
    """`source` of brain-api.v1 for one package: the commit of the work tree it is in (none: it is in no work tree), the sha256 of
    what differs from that commit (none: nothing does) and of all its files, and the installer that made the release."""
    commit = head(folder)
    patch = patch_of(folder) if commit else b""
    return {"commit": commit, "patch_sha256": hashlib.sha256(patch).hexdigest() if patch else None,
            "files_sha256": files_sha256(read_files(folder)), "installer": installer().made_by}


def refuse_edited_installer():
    """What an install writes is judged by the installer that was reviewed, so one that differs from its base, or from its release,
    writes nothing. It may look."""
    edited = installer().edited
    if edited:
        raise Refused("this installer was edited, so it can only look (try): %s" % edited)


def installer() -> Installer:
    """The installer's own commit, "+changed" when anything but package files differs from its base; in a copy without git, the build
    it was released as. Asked once a run: the answer cannot change while the run lasts."""
    with ONCE:
        return checked()


@functools.cache
def checked() -> Installer:
    try:
        boundary.packages_only([INSTALLER])
        edited = None
    except boundary.NotMain as error:
        edited = str(error)
    commit = head(INSTALLER)
    if commit:
        return Installer(commit + ("+changed" if edited else ""), edited)
    try:
        return Installer(released_copy.build_of(), edited)
    except released_copy.Differs as error:
        raise Refused(str(error)) from error


def head(folder):
    found = git(folder, "rev-parse", "HEAD")
    return found.decode().strip() if found else None


def patch_of(folder):
    """What differs in the folder from the commit, as one patch: staged or not, and every untracked file. A link counts as what it
    says, never as what it leads to."""
    out = [git(folder, "diff", "--binary", "HEAD", "--", ".") or b""]
    for path in (git(folder, "ls-files", "-z", "--others", "--exclude-standard", "--", ".") or b"").split(b"\0"):
        if path:
            out.append(subprocess.run(["git", "-C", folder, "diff", "--binary", "--no-index", "--", "/dev/null", os.fsdecode(path)],
                                      capture_output=True).stdout)
    return b"".join(out)


def files_sha256(files):
    whole = hashlib.sha256()
    for path in sorted(files):
        whole.update(path.encode() + b"\0" + files[path] + b"\0")
    return whole.hexdigest()


def git(folder, *args):
    """What git says of the folder; None outside a work tree, or with no git here. Any other failure is refused with git's words."""
    try:
        ran = subprocess.run(["git", "-C", folder, *args], capture_output=True)
    except FileNotFoundError:
        return None
    if ran.returncode == 0:
        return ran.stdout
    said = ran.stderr.decode(errors="replace").strip()
    if "not a git repository" in said or not os.path.isdir(folder):
        return None
    raise Refused("git %s in %s failed: %s" % (" ".join(args), folder, said[:300]))
