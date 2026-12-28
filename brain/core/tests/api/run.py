"""Runs the API's tests that need no database, side by side, and prints each that fails. Every test is a script of its own.

  python3 core/tests/api/run.py                the whole folder
  python3 core/tests/api/run.py signin agent   the tests whose path holds one of these words

It exits 1 when a test fails. The tests under NEEDS_API read a running API and its database: they are named here, counted and left out."""

import concurrent.futures
import glob
import os
import subprocess
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
NEEDS_API = {
    "mcp/test_endpoint.py", "mcp/test_group_tools.py", "mcp/test_mcp_loop.py", "mcp/test_mcp_open.py", "records/test_create_in.py",
    "records/test_doors.py", "records/test_ends.py", "records/test_flow.py", "records/test_get_node_pages.py",
    "records/test_grouped_writes.py", "records/test_history.py", "records/test_joining.py", "records/test_listen.py",
    "records/test_locks.py", "records/test_merge.py", "records/test_nodes.py", "records/test_old_data.py", "records/test_own_id.py",
    "records/test_releases_written.py", "records/test_rights.py", "records/test_search_locks.py", "records/test_shapes.py", "records/test_stream.py",
    "records/test_walk.py", "request/test_findings.py", "request/test_leak.py", "request/test_open_transaction.py",
    "request/test_request.py", "request/test_task_bound.py", "request/test_task_identity.py", "runs/test_broken_stops_nobody.py", "runs/test_fact_source.py",
    "runs/test_require_a_fact.py", "runs/test_run_tells_its_end.py", "runs/test_writes_as_its_identity.py",
    "mcp/test_endpoint.py", "mcp/test_group_tools.py", "mcp/test_mcp_loop.py", "mcp/test_mcp_open.py", "request/test_findings.py", "request/test_leak.py", "request/test_open_transaction.py",
    "request/test_request.py", "request/test_task_bound.py", "request/test_task_identity.py", "runs/test_lifecycle.py",
    "server/test_account.py", "server/test_counters.py", "server/test_landing.py", "server/test_render.py",
    "server/test_settings_node.py", "tools/test_tool_ops.py",
    "mcp/test_mcp_serves_a_signed_in_person.py",
    "mcp/test_mcp_shows_no_record_of_another.py",
    "records/test_create_in.py",
    "records/test_doors.py",
    "records/test_ends.py",
    "records/test_flow.py",
    "records/test_get_node_pages.py",
    "records/test_grouped_writes.py",
    "records/test_history.py",
    "records/test_joining.py",
    "records/test_listen.py",
    "records/test_locks.py",
    "records/test_merge.py",
    "records/test_nodes.py",
    "records/test_old_data.py",
    "records/test_own_id.py",
    "records/test_releases_written.py",
    "records/test_rights.py",
    "records/test_search_locks.py",
    "records/test_shapes.py",
    "records/test_stream.py",
    "records/test_walk.py",
    "request/test_a_bearer_names_its_caller.py",
    "request/test_a_missing_right_closes.py",
    "request/test_no_database_text_reaches_a_caller.py",
    "request/test_one_request_writes_once.py",
    "runs/test_lifecycle.py",
    "server/test_paths_nobody_serves.py",
    "server/test_ready_and_stops.py",
    "signin/test_accounts_for_tests.py",
    "tools/test_tool_inputs_are_checked.py",
}
AT_ONCE = int(os.environ.get("TESTS_AT_ONCE", "8"))
SECONDS = 300


def one(path):
    """(path, exit code, what it printed)"""
    try: done = subprocess.run([sys.executable, "-B", path], cwd=BRAIN, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=SECONDS)
    except subprocess.TimeoutExpired: return path, "no end in %d s" % SECONDS, ""
    return path, done.returncode, done.stdout


def main(words):
    found = sorted(os.path.relpath(f, BRAIN) for f in glob.glob(os.path.join(BRAIN, "core", "tests", "api", "**", "test_*.py"), recursive=True))
    gone = NEEDS_API - {os.path.relpath(f, "core/tests/api") for f in found}
    if gone: print("named in NEEDS_API, not in the folder: %s" % ", ".join(sorted(gone))); return 1
    asked = [f for f in found if not words or any(w in f for w in words)]
    offline = [f for f in asked if os.path.relpath(f, "core/tests/api") not in NEEDS_API]
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool: results = list(pool.map(one, offline))
    failed = [r for r in results if r[1] != 0]
    for path, code, out in failed: print("FAIL %s (%s)\n%s" % (path, code, "\n".join("  " + x for x in out.splitlines()[-25:])))
    print("api tests: %d ok, %d failed, %d need a running API" % (len(results) - len(failed), len(failed), len(asked) - len(offline)))
    return 1 if failed or not offline else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
