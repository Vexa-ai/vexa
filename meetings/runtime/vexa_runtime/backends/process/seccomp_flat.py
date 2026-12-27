"""seccomp_flat.py — a seccomp profile in Docker's form, written in the form a container runtime reads from a node.

Docker's form has conditions (``includes``, ``excludes``, ``archMap``, ``minKernel``), which Docker resolves when it starts a
container. A Localhost profile on a Kubernetes node is the OCI runtime structure, which has no conditions. :func:`flat`
resolves them for a process with no capability, on one architecture, on a kernel of a given version or later: a rule whose
conditions hold is kept without them, any other rule is left out. :func:`check` says whether a profile has that form.

    python3 seccomp_flat.py flat <profile.json> [amd64|arm64]    prints the flat profile, checked
    python3 seccomp_flat.py check <flat.json>                    exit 1, and what is wrong, when the file is not one

Standard library only: this file also runs on its own, outside the runtime's package.
"""
from __future__ import annotations

import json
import sys

MACHINES = {"amd64": "SCMP_ARCH_X86_64", "arm64": "SCMP_ARCH_AARCH64"}
#: What a browser's sandbox needs, allowed without a condition.
SANDBOX_CALLS = ("chroot", "clone", "unshare")
ENOSYS = 38
#: The system calls that seccomp-userns.json beside this file allows only with a capability. The flat form has no rule for them.
WITH_A_CAPABILITY = frozenset("""
    acct bpf clock_settime clock_settime64 delete_module fanotify_init finit_module fsconfig fsmount fsopen fspick get_mempolicy
    init_module ioperm iopl kcmp lookup_dcookie lsm_get_self_attr lsm_list_modules lsm_set_self_attr mbind mount mount_setattr
    move_mount open_by_handle_at open_tree perf_event_open pidfd_getfd process_madvise quotactl quotactl_fd reboot
    set_mempolicy set_mempolicy_home_node setdomainname sethostname setns settimeofday stime syslog umount umount2 vhangup""".split())
#: System calls that seccomp-userns.json has no rule for. The flat form has none either.
TO_NOBODY = frozenset("add_key keyctl kexec_file_load kexec_load pivot_root request_key swapon swapoff userfaultfd".split())


def _kernel(text: str) -> tuple:
    return tuple(int(n) for n in text.split(".")[:2])


def _holds(rule: dict, arch: str, kernel: tuple) -> bool:
    inc, exc = rule.get("includes") or {}, rule.get("excludes") or {}
    unknown = (set(inc) | set(exc)) - {"caps", "arches", "minKernel"}
    if unknown:
        raise ValueError(f"a condition this does not know: {sorted(unknown)}")
    if inc.get("caps") or arch in (exc.get("arches") or []):
        return False
    if inc.get("arches") and arch not in inc["arches"]:
        return False
    if inc.get("minKernel") and kernel < _kernel(inc["minKernel"]):
        return False
    return not (exc.get("minKernel") and kernel >= _kernel(exc["minKernel"]))


def flat(profile: dict, arch: str = "amd64", kernel: str = "4.8") -> dict:
    """``profile`` for a process with no capability on ``arch``, on ``kernel`` or a later one."""
    profile = json.loads(json.dumps(profile))     # the caller's own stays as it is
    unknown = set(profile) - {"defaultAction", "defaultErrnoRet", "archMap", "syscalls"}
    if unknown:
        raise ValueError(f"a field this does not know: {sorted(unknown)}")
    if arch not in MACHINES:
        raise ValueError(f"an architecture this does not know: {arch!r}")
    native = MACHINES[arch]
    (subs,) = [m.get("subArchitectures") or [] for m in profile["archMap"] if m["architecture"] == native]
    out = {k: profile[k] for k in ("defaultAction", "defaultErrnoRet") if profile.get(k) is not None}
    out["architectures"] = [native, *subs]
    out["syscalls"] = []
    for rule in profile["syscalls"]:
        unknown = set(rule) - {"names", "action", "errnoRet", "args", "comment", "includes", "excludes"}
        if unknown:
            raise ValueError(f"a field of a rule this does not know: {sorted(unknown)}")
        if _holds(rule, arch, _kernel(kernel)):
            out["syscalls"].append({k: rule[k] for k in ("names", "action", "errnoRet", "args")
                                    if rule.get(k) not in (None, [])})
    return out


def check(p: dict) -> list:
    """What is wrong with a flat profile, one line each; empty when nothing is."""
    wrong = []
    extra = set(p) - {"defaultAction", "defaultErrnoRet", "architectures", "syscalls"}
    extra |= {k for r in p.get("syscalls", []) for k in set(r) - {"names", "action", "errnoRet", "args"}}
    if extra:
        wrong.append(f"fields that the flat form does not have: {sorted(extra)}")
    if p.get("defaultAction") != "SCMP_ACT_ERRNO" or p.get("defaultErrnoRet", 1) != 1:
        wrong.append("a system call without a rule is not refused with EPERM")
    if (p.get("architectures") or [None])[0] not in MACHINES.values():
        wrong.append("no architecture is named, or one this does not know")
    rules: dict = {}
    for r in p.get("syscalls", []):
        for name in r["names"]:
            rules.setdefault(name, []).append((r["action"], r.get("errnoRet"), bool(r.get("args"))))
    for name, given in sorted(rules.items()):
        if any(action not in ("SCMP_ACT_ALLOW", "SCMP_ACT_ERRNO") for action, _, _ in given):
            wrong.append(f"{name}: an action other than allow or errno")
        if len({(action, errno) for action, errno, _ in given}) > 1:
            wrong.append(f"{name}: two rules that say different things")
    for name in sorted((WITH_A_CAPABILITY | TO_NOBODY) & set(rules)):
        wrong.append(f"{name}: has a rule, and must have none")
    if rules.get("clone3") != [("SCMP_ACT_ERRNO", ENOSYS, False)]:
        wrong.append(f"clone3: not answered with errno {ENOSYS}")
    for name in SANDBOX_CALLS:
        if ("SCMP_ACT_ALLOW", None, False) not in rules.get(name, []):
            wrong.append(f"{name}: not allowed without a condition")
    return wrong


def main(argv: list) -> int:
    if not (len(argv) == 2 and argv[0] in ("flat", "check") or len(argv) == 3 and argv[0] == "flat"):
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as f:
        profile = json.load(f)
    if argv[0] == "flat":
        try:
            profile = flat(profile, *argv[2:])
        except ValueError as e:
            print(f"NOT MADE FLAT: {e}", file=sys.stderr)
            return 1
    wrong = check(profile)
    for line in wrong:
        print(f"NOT A FLAT PROFILE: {line}", file=sys.stderr)
    if wrong:
        return 1
    print(json.dumps(profile, indent="\t") if argv[0] == "flat" else f"{argv[1]}: flat, checked")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
