"""gitenv.py — environment pieces for git: the repo-discovery scrub and transport pinning.

Git itself is never started from here: every git subprocess in this domain goes through
``shared.gitexec.run_git`` (``tests/test_git_single_path.py`` enforces it), which applies the
discovery scrub below and much more. What remains here is what other code needs on its own:

* ``GIT_REPO_DISCOVERY_VARS`` / ``scrubbed_git_env`` — git HOOKS export ``GIT_DIR`` (and sometimes
  ``GIT_WORK_TREE`` / ``GIT_INDEX_FILE``) into the hook process, and any descendant git that
  inherits them operates on the EXPORTED repo with its own cwd as the work tree. That is how the
  pre-push gate run once destroyed a branch: ``shared/checks/hooks/pre-push`` → ``pnpm gates`` → pytest, and
  a test's ``git add -A && git commit`` in a tmp workspace rewrote the branch being pushed (~180
  junk commits deleting the tree). The test session scrubs these at import (``tests/conftest.py``).
* ``git_transport`` — what a NETWORK op runs with: the transports it may use, derived from the URL
  it was given (``transport_env``, below), and the connection pinned to the remote's checked
  addresses (``shared.git_egress``). Every network call site uses it; ``transport_env`` /
  ``pinned_git_env`` are its unpinned halves.

(``llm/ports.py`` keeps a small module-local twin of the discovery scrub for the harness CLIs it
launches — the llm module imports nothing from product code so it stays liftable.)
"""
from __future__ import annotations

import os
import re
from typing import NamedTuple

# Every env var that redirects git's repo/worktree/index/object discovery away from cwd.
GIT_REPO_DISCOVERY_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_COMMON_DIR",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def scrubbed_git_env(**overrides: str) -> dict[str, str]:
    """The child env for a git subprocess: ``os.environ`` minus every repo-discovery redirect,
    plus ``overrides`` (e.g. ``GIT_ASKPASS="true"``). Guarantees cwd-based repo discovery."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_REPO_DISCOVERY_VARS}
    env.update(overrides)
    return env


# ── transport pinning ─────────────────────────────────────────────────────────────────────────────
# A git URL names a TRANSPORT, and two of git's transports are not network fetches at all: ``ext::``
# runs a shell command, and ``file://`` (or a bare path) reads this host's disk. Neither is disabled
# by default, so a caller-supplied repository reaches them unless we say otherwise.
#
# ``GIT_ALLOW_PROTOCOL`` is the mechanism, and it is deliberately the ONLY one used here. The
# ``protocol.<name>.allow`` config keys express the same intent, but git ignores them entirely when
# ``GIT_ALLOW_PROTOCOL`` is set (verified: an allow-list of ``https:ssh`` still refuses ``file`` with
# ``protocol.file.allow=always`` injected via ``GIT_CONFIG_*``), so injecting both adds no protection
# and would clobber the ``GIT_CONFIG_*`` slots this module promises to leave to its callers.
#
# The list is derived from the URL's OWN transport rather than fixed, which is what lets the fixtures
# keep cloning from a local path while a remote URL can never silently downgrade to one: an
# ``https://`` clone that redirects to ``file://`` or ``ext::`` is refused by git itself.
_URL_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*)://")
_HELPER_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*::")
_SCP_LIKE = re.compile(r"^[A-Za-z0-9._-]+@(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+):")

#: What a remote fetch may ever use. ``file`` is added only for a reference that is itself a local
#: path; ``ext`` and ``git`` appear in no list at all.
REMOTE_TRANSPORTS = ("https", "ssh")


def git_transports_for(url: str | None) -> tuple[str, ...]:
    """The transports git may use to fetch ``url`` — the narrowest set that still lets it succeed."""
    v = (url or "").strip()
    if not v or _HELPER_SCHEME.match(v):
        return REMOTE_TRANSPORTS            # a helper (``ext::``) is named by nothing we allow
    m = _URL_SCHEME.match(v)
    if m:
        scheme = m.group(1).lower()
        # A transport is carried only when the reference ITSELF named it — never as a downgrade
        # target. So an ``https`` URL that redirects to ``http`` or ``file://`` is refused by git,
        # while a reference that was always ``http://`` or ``file://`` still works.
        #
        # This is deliberately NOT the gate on what a caller may ask for: that is
        # ``control_plane.repo_ref.assert_allowed_scheme``, which refuses ``file://`` and ``ext::``
        # outright at every route. The two do different jobs — this one narrows git to what THIS
        # reference needs, that one decides which references a caller may name at all.
        if scheme in ("http", "file"):
            return (*REMOTE_TRANSPORTS, scheme)
        return REMOTE_TRANSPORTS
    if _SCP_LIKE.match(v):
        return REMOTE_TRANSPORTS            # ``git@host:owner/repo`` → ssh
    return (*REMOTE_TRANSPORTS, "file")     # a scheme-less LOCAL path (an opted-in local repo root)


def transport_env(url: str | None) -> dict[str, str]:
    """The one variable a NETWORK git op adds to :func:`shared.gitexec.run_git`'s environment:
    ``GIT_ALLOW_PROTOCOL`` pinned to what ``url`` legitimately needs. ``run_git`` opens no transport
    by default (``protocol.allow=never``), so an op that omits this cannot reach any remote."""
    env = {"GIT_ALLOW_PROTOCOL": ":".join(git_transports_for(url))}
    # A provider the operator configured with a private CA: git trusts exactly that CA for this one
    # operation, whose URL is on that provider (``shared.git_provider``). Any other URL keeps the
    # system trust.
    ca = _provider_ca(url)
    if ca:
        env["GIT_SSL_CAINFO"] = ca
    return env


class GitTransport(NamedTuple):
    """What ONE network git op adds to :func:`shared.gitexec.run_git`: ``config`` goes before the
    subcommand (``run_git(cwd, *t.config, "fetch", …)``) and ``env`` into its environment."""
    env: dict
    config: tuple


def git_transport(url: str | None, *, ssh_command: str | None = None) -> GitTransport:
    """The transport for a NETWORK git op against ``url``: :func:`transport_env`, plus the remote's
    host checked and the connection PINNED to the checked addresses (``shared.git_egress``).

    Raises ``shared.git_egress.GitEgressRefused`` — before any git process exists — when the host
    leads inside the deployment, is not resolvable now, or the operator's allow-list is malformed.
    ``ssh_command`` is the ``GIT_SSH_COMMAND`` the op would otherwise run (a deploy key's); the
    pinned command extends it, so the caller passes it here instead of beside the result."""
    from shared import git_egress    # lazily: git_egress → git_provider → (this module, lazily)

    env = transport_env(url)
    config: tuple = ()
    remote = git_egress.remote_of(url)
    if remote is not None:
        ips = git_egress.checked_addresses(remote.host, at_connect=True)
        if ips:
            if remote.scheme == "ssh":
                env["GIT_SSH_COMMAND"] = git_egress.pin_ssh_command(remote, ips, ssh_command)
            else:
                config = git_egress.pin_config(remote, ips)
    if ssh_command and "GIT_SSH_COMMAND" not in env:
        env["GIT_SSH_COMMAND"] = ssh_command
    return GitTransport(env, config)


def _provider_ca(url: str | None) -> str | None:
    if not url or not url.strip().lower().startswith("https://"):
        return None
    from shared import git_provider   # lazily: gitenv is imported by modules git_provider never needs
    try:
        return git_provider.ca_file_for(url)
    except ValueError:
        return None


def pinned_git_env(url: str | None, **overrides: str) -> dict[str, str]:
    """:func:`scrubbed_git_env` plus a transport allow-list pinned to what ``url`` legitimately needs.

    Pass this — not ``scrubbed_git_env`` — to every git subprocess that performs a NETWORK op with a
    URL that came, however indirectly, from a caller."""
    env = scrubbed_git_env(**overrides)
    env.setdefault("GIT_ALLOW_PROTOCOL", ":".join(git_transports_for(url)))
    return env
