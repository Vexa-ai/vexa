from base import TheGroup
from pkg import Access, Field, Node


class CallText(Node):
    """The words of a call someone sent in themselves (extract_records): who was in it and what was said, as plain text, About
    its Meeting. The recap reads it where a bot's call has a Transcript. Filed in the sender's own Meetings, so only they see it."""
    text = Field(max=200000, required=True, note="the transcript, one turn a line: \"Name: words\"")
    participants = Field(max=200, many=True, required=True, note="who was in the call, by name as the transcript names them")
    access = Access(see=TheGroup, change=TheGroup)
