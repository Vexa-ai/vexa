"""A voice note's audio in Redis: one stream per note, written here, read in order by its bot.
Audio sent while the bot boots waits in the stream."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.workload_redis import voice_note_stream
from vexa_meeting_api.outputs.voice_notes.ports import AudioStreamWriter

PLATFORM = "voice_note"

#: Entry fields: an audio frame, the end marker, a keepalive.
FIELD_FRAME, FIELD_END, FIELD_ALIVE = "f", "end", "alive"


def sample_count_key(stream: str) -> str:
    """The key holding a note's running sample count, which survives a reconnect."""
    return f"{stream}:samples"


async def drop_voice_note_stream(writer: AudioStreamWriter, meeting_id: int) -> None:
    """Remove a meeting's stream and sample count: the note ended, or the meeting was erased."""
    await writer.drop(voice_note_stream(int(meeting_id)))
