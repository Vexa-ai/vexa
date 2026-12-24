"""Hot bots: what each launch runs (its join module, its page capture script, its values),
chosen from one signed rollout (bot-hot.v1). The folder's one door."""
from vexa_meeting_api.bots.hot import autostop
from vexa_meeting_api.bots.hot.bounds import BOUNDS
from vexa_meeting_api.bots.hot.choice import newer_used
from vexa_meeting_api.bots.hot.deployment import at_boot, default_hot_bots
from vexa_meeting_api.bots.hot.launch_config import ENV_VAR, without_setting
from vexa_meeting_api.bots.hot.report import sanitize_report

__all__ = [
    "BOUNDS",
    "ENV_VAR",
    "at_boot",
    "autostop",
    "default_hot_bots",
    "newer_used",
    "sanitize_report",
    "without_setting",
]
