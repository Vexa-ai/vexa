from base import ThePerson
from pkg import Access, Node


# ── The person's own yes to their agent reading their calls, and the past calls it lets in ─────────────────────────────────────
#    The yes is the person's own record: their Allow tool makes it in their own key space (own_key, a re-press brings it back,
#    existing "unend") and files it in their own Meetings ($account); their Stop tool ends it. Meta written_by: no other tool and no
#    automation or mapping of any package makes, edits, ends or unends one (pkg refuses it at compile). The history
#    sweep loops the yeses of every person whose live vexa-meetings Grant names Meetings (for_each.grant), reads their own list as
#    them, two pages of 20 an hour from where the last hour stopped (next.resume, the cursor per yes), into rows of its own kind
#    (PastCall, never VexaBot: RecapFromSweep and ParticipantsFromSweep fire on those), and files the same keyed recap job
#    (vexa_recap:<id>) per completed call. An ended yes is absent: not listed, an item queued before it refused at run, and each
#    row's job checks the yes again (require on the row's `on`, the yes it was read under) ─────────────────────────────────────
class AgentReadsMyCalls(Node):
    """A person's own yes: their agent may read their past calls, so Meetings files a "Recap this call" job for each, a few an
    hour. One a person, in their own key space at their Allow tool's key, filed in their own Meetings. Made, and brought back, only
    by AllowAgentReadsMyCalls; ended only by StopAgentReadsMyCalls."""
    access = Access(see=ThePerson, change=ThePerson)

    class Meta:
        written_by = ["AllowAgentReadsMyCalls", "StopAgentReadsMyCalls"]
