from base import TheGroup
from pkg import Access, Field, Node


class Transcript(Node):
    """A call's words and sound, holding neither: seeing it is the right to read them (transcript.get, transcript.live,
    recording.media through the core's reader and bytes doors), apart from seeing the call. Keyed vexa_transcript:<Meetings id>,
    About its call."""
    vexa_id = Field(max=40, required=True, note="the Meetings id of the call it stands for; its key, vexa_transcript:<id>, as the calls are vexa_meeting:<id>")
    platform = Field(max=40, note="the call's platform, a key of the Platforms package's platforms Declaration: an argument a reader's transcript call is bound to")
    native_meeting_id = Field(max=200, note="the platform's own meeting code: the other bound argument")
    connection = Field(max=40, note="the Connection its words are asked on")
    vexa_user = Field(max=80, note="the Meetings user id the call belongs to")

    access = Access(see=TheGroup, change=TheGroup)
