"""Each child's output: one log file per workload, and its tail in the runtime's own log the first
time a child is seen to have crashed.
"""
from __future__ import annotations

import os
import tempfile

from vexa_runtime.backends.process.safe_fs import open_trusted_dir
from vexa_runtime.spec.names import name_component

#: Where a root runtime keeps the logs when `PROCESS_LOG_DIR` is unset: beside the children's HOMEs, in
#: a directory only root can reach, never under the shared /tmp.
ROOT_LOG_DIR = "/var/lib/vexa-runtime/logs"
#: How much of a crashed child's log goes into the runtime's own log. The whole file stays on disk.
TAIL_BYTES = 4096


def log_dir() -> str:
    """`PROCESS_LOG_DIR`, else a root runtime's fixed directory, else a directory under the temp dir."""
    configured = os.environ.get("PROCESS_LOG_DIR")
    if configured:
        return configured
    return ROOT_LOG_DIR if os.geteuid() == 0 else os.path.join(tempfile.gettempdir(), "vexa-workloads")


def open_log(workload_id: str) -> tuple[str, int]:
    """The workload's log file, opened for append. Under a root runtime the directory must be one
    only root controls (made 0700) and the file is opened without following a link, 0600, so no
    child can read another's output or point root's writes elsewhere."""
    folder = log_dir()
    # One file name inside the log dir, whatever the id holds (a chat id carries the client's
    # session, which may contain `/` or `..`): name_component never yields `/` or a leading `.`.
    name = f"{name_component(workload_id)}.log"
    if os.geteuid() != 0:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        return path, os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_CLOEXEC, 0o644)
    dir_fd = open_trusted_dir(folder, create_mode=0o700)
    try:
        st = os.fstat(dir_fd)
        if st.st_uid != 0:
            raise OSError(f"{folder} is not root's")
        if st.st_mode & 0o077:
            os.fchmod(dir_fd, 0o700)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600,
                     dir_fd=dir_fd)
    finally:
        os.close(dir_fd)
    return os.path.join(os.path.normpath(folder), name), fd


def tail(path: str, limit: int = TAIL_BYTES) -> str:
    """The last bytes of a log file, as text; empty when it cannot be read."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - limit))
            return f.read().decode("utf-8", errors="replace").strip()
    except OSError:
        return ""
