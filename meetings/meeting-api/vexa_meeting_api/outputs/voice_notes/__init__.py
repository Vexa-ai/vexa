"""A voice note: a meeting with no platform to join. The person records in their browser and the
audio reaches the same bot pipeline a meeting's does."""
from vexa_meeting_api.outputs.voice_notes.audio_stream import drop_voice_note_stream
from vexa_meeting_api.outputs.voice_notes.fakes import InMemoryAudioStreamWriter
from vexa_meeting_api.outputs.voice_notes.limits import idle_timeout_sec, max_duration_sec
from vexa_meeting_api.outputs.voice_notes.ports import AudioStreamWriter
from vexa_meeting_api.outputs.voice_notes.redis_audio import RedisAudioStreamWriter
from vexa_meeting_api.outputs.voice_notes.router import build_recorder_router, build_router

__all__ = [
    "AudioStreamWriter",
    "InMemoryAudioStreamWriter",
    "RedisAudioStreamWriter",
    "build_recorder_router",
    "build_router",
    "drop_voice_note_stream",
    "idle_timeout_sec",
    "max_duration_sec",
]
