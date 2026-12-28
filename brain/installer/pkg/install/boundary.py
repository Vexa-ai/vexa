"""Which files may differ when a package is installed: a package's own, and nothing else.

The installer decides what a release may hold, so an edited one writes nothing. In a work tree only the packages folder
(corepath.packages_root()) may differ from the tree's base, its merge-base with the origin/main this clone already has, or the commit
VEXA_PKG_BASE names when that commit is already on one of the shared branches (BASE_BRANCHES) as this clone has them. Nothing is fetched,
and whether main moved since decides nothing.

A released copy has no git history: its own tree must then be, byte for byte, the files its release names (install/released_copy.py), and the
packages stand outside it, where nothing is compared.

This vouches for the files here. What a release takes from the packages it uses is read as the brain has them in force
(install/in_force.py), not from this tree."""
import os
import re
import subprocess

from pkg.install import released_copy
from pkg import OPEN, packages_root


class NotMain(Exception):
    pass


def git(top, *args):
    try:
        r = subprocess.run(["git", "-C", top, *args], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))   # git's words in English: read below
    except FileNotFoundError:
        raise NotMain("git is not on this machine")
    if r.returncode:
        raise NotMain("git %s in %s failed: %s" % (" ".join(args), top, (r.stderr or r.stdout).strip()[:300]))
    return r.stdout.strip()


def work_tree(folder):
    """the top of the git work tree a folder lies in; None when it lies in none, or when git is not on this machine. Any other refusal
    of git (a work tree owned by another user, a broken repository) is NotMain with git's own words: the folder is one, and git says why
    it will not read it"""
    try:
        return git(os.path.abspath(folder), "rev-parse", "--show-toplevel")
    except NotMain as error:
        if str(error) == "git is not on this machine" or "not a git repository" in str(error):
            return None
        raise


BASE_BRANCHES = ("origin/main", "origin/1.0", "origin/live")   # the shared branches a named base must already be on


def is_ancestor(here, a, b):
    return subprocess.run(["git", "-C", here, "merge-base", "--is-ancestor", a, b], capture_output=True).returncode == 0


def base_ref(top=None):
    """what the tree is diffed against: the install's base commit the caller names (VEXA_PKG_BASE: the live branch's sha, or main's),
    taken only as a full 40-hex sha that is an ancestor of HEAD and already on a shared branch (BASE_BRANCHES, as this clone has them),
    so a commit made only here is not taken, by mistake, as the base its own changes are measured from (a guard against mistakes: the
    clone's own refs decide it); else origin/main as this clone has it, and a clone without it is refused"""
    named = os.environ.get("VEXA_PKG_BASE", "")
    if re.fullmatch(r"[0-9a-f]{40}", named):
        here = top or os.getcwd()
        if is_ancestor(here, named, "HEAD") and any(is_ancestor(here, named, b) for b in BASE_BRANCHES):
            return named
    return "origin/main"


def base_not_taken(top, ref):
    """the words a refusal adds when VEXA_PKG_BASE names a base that base_ref did not take (`ref`), so the caller learns its base was
    ignored"""
    named = os.environ.get("VEXA_PKG_BASE", "")
    if not named or ref == named:
        return ""
    return ("; VEXA_PKG_BASE %s was not taken: it counts only as a full commit id of 40 lower-case hex digits that HEAD holds and that %s already holds, as "
            "this clone has them" % (named[:64], " or ".join(BASE_BRANCHES)))


def packages_prefix(top):
    """the packages folder as a path in the work tree top, with its trailing slash; None when it lies outside top (then
    nothing in top may differ). Refused (NotMain) when pkg's own tree (brain/) or the work tree top lies inside it: a packages
    folder set wrong never lets the installer or the core count as package files (nor one inside them: packages_only)."""
    pk, tp = os.path.realpath(packages_root()), os.path.realpath(top)
    for inside in (os.path.realpath(OPEN), tp):
        if inside == pk or inside.startswith(pk + os.sep):
            raise NotMain("the packages folder %s holds %s: set PKG_PACKAGES to the packages folder itself" % (pk, inside))
    rel = os.path.relpath(pk, tp)
    if rel in (os.curdir, os.pardir) or rel.startswith(os.pardir + os.sep):
        return None
    return rel.replace(os.sep, "/") + "/"


def is_package_file(path, prefix, plain=()):
    """a path under the packages folder that a package holds: <prefix><name>/... or legacy <prefix><n>_<name>/..., or the folder's own README.md; anything
    else in it (a deploy tool, a script beside the packages) is not package data"""
    if not prefix or not path.startswith(prefix):
        return False
    rest = path[len(prefix):]
    folder, slash, _ = rest.partition("/")
    if slash and folder in plain:
        return True
    return rest == "README.md" or re.match(r"[0-9]+_[A-Za-z0-9_-]+/", rest) is not None


def packages_only(roots):
    """None when, in each root's work tree, nothing but the packages folder (packages_root()) differs from its base (tracked changes, staged or not, and
    untracked files); else NotMain naming the first other path. No fetch: the origin/main ref as this clone has it"""
    if work_tree(OPEN) is None:
        return released(roots)
    pk, own = os.path.realpath(packages_root()) + os.sep, os.path.realpath(OPEN) + os.sep
    if pk.startswith(own) and not pk.startswith(own + "packages" + os.sep):
        raise NotMain("the packages folder %s lies in the installer's own tree: only %spackages holds packages there" % (pk, own))
    tops = []
    for root in roots:
        top = git(os.path.abspath(root), "rev-parse", "--show-toplevel")
        if top not in tops:
            tops.append(top)
    for top in tops:
        ref = base_ref(top)
        not_taken = base_not_taken(top, ref)
        try:
            base = git(top, "merge-base", "HEAD", ref)
        except NotMain as error:
            raise NotMain("%s: no base in %s to compare HEAD with, so package files cannot be told from the rest (%s)%s" % (top, ref, error, not_taken))
        changed = [x for x in git(top, "diff", "--name-only", "--no-renames", base).splitlines() if x]
        changed += [x for x in git(top, "ls-files", "--others", "--exclude-standard").splitlines() if x]
        mine = packages_prefix(top)
        # A plain name is admitted only directly below the package root and with a manifest.
        plain = set()
        if mine:
            for rel in changed:
                if not rel.startswith(mine):
                    continue
                name = rel[len(mine):].partition("/")[0]
                folder = os.path.join(top, mine, name)
                manifest = os.path.join(folder, "package.py")
                if (re.fullmatch(r"[a-z][a-z0-9_]*", name) and not os.path.islink(folder)
                        and not os.path.islink(manifest) and os.path.isfile(manifest)):
                    plain.add(name)
        # Anything else (the core, the installer itself, schema, deploy, CI) goes through review and a release, never through an install.
        other = [x for x in changed if not is_package_file(x, mine, plain)]
        if other:
            raise NotMain("%s: an install takes package files only; %d other paths differ from its base %s (first: %s)%s"
                          % (top, len(other), base[:12], other[0], not_taken))


def released(roots):
    """packages_only() for a released copy: the whole tree is what its release names, file by file. The packages are the tree's
    own (packages/ at its top, named by that same list, so a changed one is refused too) or lie outside the tree"""
    try:
        released_copy.check(OPEN)
    except released_copy.Differs as e:
        raise NotMain(str(e))
    if packages_prefix(OPEN) not in (None, "packages/"):
        raise NotMain("the packages folder lies inside %s: use the packages/ released there, or keep packages outside the released tree" % OPEN)
    held, own = os.path.realpath(packages_root()) + os.sep, os.path.realpath(OPEN) + os.sep
    for root in roots:
        at = os.path.realpath(root) + os.sep
        if not at.startswith((held, own)):
            raise NotMain("%s lies outside the packages folder %s" % (root, held))
