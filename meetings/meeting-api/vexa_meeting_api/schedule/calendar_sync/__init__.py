"""calendar_sync — ICS feed → planned meetings (see README.md).

``parse_ics`` and ``sync_user`` decide; ``fetch_ics`` and ``fetch_configs`` reach out; ``run_user_sync``
is one person's whole pass, used by the background sweep and by "sync now" alike.
"""
from vexa_meeting_api.schedule.calendar_sync.changeover import local_time_changeover
from vexa_meeting_api.schedule.calendar_sync.connections import CalendarConfigsUnavailable, active_configs, fetch_configs
from vexa_meeting_api.schedule.calendar_sync.fetch import build_ics_client, fetch_ics
from vexa_meeting_api.schedule.calendar_sync.ics import parse_ics
from vexa_meeting_api.schedule.calendar_sync.runner import run_user_sync
from vexa_meeting_api.schedule.calendar_sync.stamps import aggregate_stamps, read_stamp, store_stamp
from vexa_meeting_api.schedule.calendar_sync.sweep import sync_all_users
from vexa_meeting_api.schedule.calendar_sync.sync import sync_user
from vexa_meeting_api.schedule.calendar_sync.sync_now import build_user_sync

__all__ = ["parse_ics", "sync_user", "fetch_ics", "fetch_configs", "build_ics_client",
           "CalendarConfigsUnavailable", "local_time_changeover",
           "run_user_sync", "aggregate_stamps", "store_stamp", "read_stamp",
           "active_configs", "sync_all_users", "build_user_sync"]
