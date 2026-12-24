"""Which files a release was made from: the commit, what differed from it, and which installer made it.

The brain keeps this beside the release, so anyone can find the lines a record came from.
"""
import hashlib
import os
import subprocess

from pkg import released_copy
from pkg.read import Refused, files as read_files

from . import boundary

INSTALLER = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # brain/installer


def source_of(folder) -> dict:
    """`source` of brain-api.v1 for one package: the commit of the work tree it is in (none: it is in no work tree), the sha256 of
    what differs from that commit (none: nothing does) and of all its files, and the installer that made the release."""
    commit = head(folder)
    patch = patch_of(folder) if commit else b""
    return {"commit": commit, "patch_sha256": hashlib.sha256(patch).hexdigest() if patch else None,
            "files_sha256": files_sha256(read_files(folder)), "installer": installer()}


def refuse_edited_installer():
    """What an install writes is judged by the installer that was reviewed, so one that differs from its base, or from its release,
    writes nothing. It may look."""
    try:
        boundary.packages_only([INSTALLER])
    except boundary.NotMain as error:
        raise Refused("this installer was edited, so it can only look (try): %s" % error) from error


def installer():
    """The installer's own commit, or the build its copy was released as; "+changed" when it was edited"""
    commit = head(INSTALLER)
    if commit:
        return commit + ("+changed" if patch_of(INSTALLER) else "")
    try:
        return released_copy.build_of()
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
    """What git says of the folder; None outside a work tree, or with no git here"""
    try:
        ran = subprocess.run(["git", "-C", folder, *args], capture_output=True)
    except FileNotFoundError:
        return None
    return ran.stdout if ran.returncode == 0 else None
