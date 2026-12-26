"""Run INSIDE a booted Lite container (`make -C meetings/shared/deploy/lite test` pipes it to `docker exec -i … python3 -`):
read every process's environment and check that each secret in HOLDERS is held by the programs that read
it — and by nothing else: not supervisord, not any other program, not a bot
the runtime spawned. Exits 1 with the offending programs named; never prints a value.

Stdlib only; reads /proc as root (the container's own processes). A process the kernel will not show
(a bot that dropped to its own uid is not dumpable) is skipped: the runtime builds every child's
environment from scratch, which meetings/runtime's tests prove offline. What Docker gives every `docker exec`
and health check, all of .env, is outside what this looks at.
"""
import os
import re
import subprocess
import sys
import time

HOLDERS = {
    "RUNTIME_API_TOKEN": {"runtime", "meeting-api"},
    "RUNTIME_CALLBACK_SECRET": {"runtime", "meeting-api"},
    "MEETING_TOKEN_SECRET": {"meeting-api"},
    "BOT_REDIS_PASSWORD_SECRET": {"meeting-api"},
}
PROGRAMS = set().union(*HOLDERS.values())
CONF = "/etc/supervisor/conf.d/vexa.conf"
PROC = "/proc"


def programs() -> dict[int, str]:
    """pid → program name for every RUNNING supervised program (group prefix dropped)."""
    out = subprocess.run(["supervisorctl", "-c", CONF, "status"], capture_output=True, text=True).stdout
    return {int(pid): name.split(":")[-1]
            for name, pid in re.findall(r"^(\S+)\s+RUNNING\s+pid (\d+)", out, flags=re.M)}


def parent(pid: int) -> int:
    with open(f"{PROC}/{pid}/stat", "rb") as f:
        return int(f.read().rsplit(b")", 1)[1].split()[1])


def held(pid: int) -> set[str]:
    with open(f"{PROC}/{pid}/environ", "rb") as f:
        return {entry.split(b"=", 1)[0].decode("ascii", "replace") for entry in f.read().split(b"\0")} & set(HOLDERS)


def main() -> int:
    deadline = time.time() + 90
    progs = programs()
    while not PROGRAMS <= set(progs.values()) and time.time() < deadline:
        time.sleep(3)
        progs = programs()
    missing = PROGRAMS - set(progs.values())
    if missing:
        print(f"  ✗ program environments: {sorted(missing)} not running", file=sys.stderr)
        return 1

    held_by = {key: set() for key in HOLDERS}
    offenders = {key: set() for key in HOLDERS}
    for entry in os.listdir(PROC):
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            keys = held(pid)
            if not keys:
                continue
            node, owner = pid, None
            while node > 1:
                if node in progs:
                    owner = progs[node]
                    break
                node = parent(node)
            if node == 0:
                continue                               # began outside the container: `docker exec`, the health check
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue                                   # exited while we looked
        for key in keys:
            # A holder program's own process holds it; so may meeting-api's helpers. A
            # child of the runtime is a bot and must not.
            if owner in HOLDERS[key] and (pid in progs or owner != "runtime"):
                held_by[key].add(owner)
            else:
                offenders[key].add(owner or f"pid {pid} (no supervised program)")
    wrong = 0
    for key, holders in HOLDERS.items():
        if offenders[key] or held_by[key] != holders:
            print(f"  ✗ {key} held by {sorted(offenders[key])}; holders seen {sorted(held_by[key])}", file=sys.stderr)
            wrong = 1
        else:
            print(f"  ✓ {key}: held by {', '.join(sorted(holders))} only")
    return wrong


if __name__ == "__main__":
    sys.exit(main())
