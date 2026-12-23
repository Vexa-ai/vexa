"""calendar_sync — ICS feed → planned meetings (see README.md).

Public surface: ``parse_ics`` / ``sync_user`` (pure logic), the production I/O adapters
``fetch_ics`` / ``fetch_configs``, and the shared one-user pass ``run_user_sync`` (+ stamp
helpers) used by BOTH the entrypoint's background poll loop and the user-facing sync-now edge.
"""
from vexa_meeting_api.schedule.calendar_sync.adapters import CalendarConfigsUnavailable, build_ics_client, fetch_configs, fetch_ics
from vexa_meeting_api.schedule.calendar_sync.changeover import local_time_changeover
from vexa_meeting_api.schedule.calendar_sync.service import parse_ics, sync_user


def __getattr__(name):  # lazy: runner imports back from this package
    if name in ("run_user_sync", "aggregate_stamps", "store_stamp", "read_stamp",
                "active_configs"):
        from vexa_meeting_api.schedule.calendar_sync import runner
        return getattr(runner, name)
    if name == "sync_all_users":
        from vexa_meeting_api.schedule.calendar_sync import sweep
        return sweep.sync_all_users
    if name == "build_user_sync":
        from vexa_meeting_api.schedule.calendar_sync import sync_now
        return sync_now.build_user_sync
    raise AttributeError(name)


__all__ = ["parse_ics", "sync_user", "fetch_ics", "fetch_configs", "build_ics_client",
           "CalendarConfigsUnavailable", "local_time_changeover",
           "run_user_sync", "aggregate_stamps", "store_stamp", "read_stamp",
           "active_configs", "sync_all_users", "build_user_sync"]
