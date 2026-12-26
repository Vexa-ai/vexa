"""webhooks.system: the operator's own targets, frozen at boot, told what happens to every meeting."""
from vexa_meeting_api.events.webhooks.system.drain import run_system_drain_loop
from vexa_meeting_api.events.webhooks.system.envelope import minimal_terminal_envelope
from vexa_meeting_api.events.webhooks.system.events import PRE_ACTIVE_STATUSES, STATUS_CHANGE_STATUSES
from vexa_meeting_api.events.webhooks.system.from_env import build_system_webhook_from_env
from vexa_meeting_api.events.webhooks.system.in_flight import drain_system_sends, track_send
from vexa_meeting_api.events.webhooks.system.pre_active import deliver_pre_active
from vexa_meeting_api.events.webhooks.system.sink import (
    SystemWebhookFanout,
    SystemWebhookSink,
    system_target_sinks,
)
from vexa_meeting_api.events.webhooks.system.targets import (
    DEFAULT_TARGET_NAME,
    SYSTEM_DEAD_LETTER_KEY,
    SYSTEM_PROCESSING_KEY,
    SYSTEM_RETRY_QUEUE_KEY,
    system_queue_keys,
)

__all__ = [
    "SystemWebhookSink", "SystemWebhookFanout", "system_target_sinks",
    "build_system_webhook_from_env",
    "DEFAULT_TARGET_NAME", "system_queue_keys",
    "SYSTEM_RETRY_QUEUE_KEY", "SYSTEM_PROCESSING_KEY", "SYSTEM_DEAD_LETTER_KEY",
    "minimal_terminal_envelope",
    "STATUS_CHANGE_STATUSES", "PRE_ACTIVE_STATUSES",
    "deliver_pre_active", "track_send", "drain_system_sends",
    "run_system_drain_loop",
]
