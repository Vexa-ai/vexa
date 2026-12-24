"""silence: one person's voice taken out of a meeting's recording, by the times of the transcript.

Asked for with the erase of their words (``meeting/record/erase_speaker.py``) and done by a background loop."""
from vexa_meeting_api.outputs.silence.job import RecordingSilencer

__all__ = ["RecordingSilencer"]
