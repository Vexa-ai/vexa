from jobs import Role
from pkg import Seeded
from .groups import MeetingsRoles


class MeetingsRole(Seeded):
    """The agent role that works this package's and Calls' jobs: recaps, people, preps (Jobs' "Work the queue")."""
    kind = Role
    inside = MeetingsRoles
    public = True    # whoever takes the role reads it
    body = {"key": "meetings", "name": "Meetings agent", "about": "Recaps ended calls, links their people, and prepares the next ones.",
            "consumes": ["meetings"], "needs": "The brain's tools (read_transcript, recap and people tools); a web search tool for a recap's web part, left out without it", "audience": "Anyone in the group",
            "bootstrap": "This role, then the practice \"Work the queue\". Each job names its own practice: Recap this call, Link this call's people, Prep this call."}
