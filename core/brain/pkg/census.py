"""pkg.census · the records no installed Type owns (unowned), counted per kind, and made substrate once he says yes.

 has three states for a record. It fits its Type; or it has a Type and fails it (misfit); or no installed Type declares its
kind (unowned). Misfit and unowned records are both substrate: read-only, never drawn by an app, rebuilt by the first agent that
needs them. Misfits are found by fits.py. This module finds the unowned.

Every install counts them: for each kind the caller can see, how many records it has and whether any installed Type, or a Type
in the release being installed, declares it. The counts go in the install's report, so the debt is shown first. Every record of
an unowned kind is unowned, so a kind is always over the 10% gate: its records are made substrate only for the kinds he
accepted for that install (accept_misfits), never by default. An install is never refused for unowned records; it reports them.

Some kinds no Type will ever declare, because the core or the install itself gives them their meaning. They are never unowned.
"""

# Kinds whose meaning is the core's own (core/api: people, groups, identities, and what offers tools) or the install's own (what
# it writes for every package). Source: the kinds core/api/*.py and pkg/install.py write or read by name.
NEVER_UNOWNED = {
    "Person", "Group", "Identity",                               # who: the core's rights are about them
    "Setup", "Tool", "Collection", "Automation",                 # what the core offers and runs
    "Type", "Kind", "Installed", "PackageRelease", "PackageInstalled",   # what the install writes for every package
}


def owned_kinds(installed_types, release_types):
    """every kind a Type declares, from the Types already installed and the ones this release brings"""
    owned = set()
    for type_body in list(installed_types) + list(release_types):
        owned.add(type_body.get("name"))
    return owned


def unowned_counts(kind_counts, owned):
    """{kind: count} -> {kind: count} for the kinds nothing owns. A record with no kind (bytes, a served file) has no Type to
    belong to, so it is never unowned."""
    return {kind: count for kind, count in sorted((k, c) for k, c in kind_counts.items() if k is not None)
            if kind not in owned and kind not in NEVER_UNOWNED}


def why(kind):
    return "no installed Type declares %s" % kind
