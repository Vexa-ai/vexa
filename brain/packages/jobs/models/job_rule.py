from base import TheGroup
from pkg import Access, Field, Node


class JobRule(Node):
    """One rule a person set for a job (steer_job, a press on the page) or the job proposed from feedback (learned): in_use rules
    are followed by every next run; proposed ones wait for the person's Keep; off ones stay in the history. A rule becomes
    in_use only by the person's press or steer: an agent never keeps its own."""
    text = Field(max=400, required=True, note="the rule, in one line: Never add a Topic for a person's first name")
    source = Field(values=["chat", "page", "learned"], required=True)
    source_label = Field(values=["From your chat", "From the page", "Learned"], note="the source as the page says it")
    state = Field(values=["in_use", "proposed", "off"], required=True)
    origin = Field(max=40, note="the id of the Meeting or fact that caused it")
    why = Field(max=300, note="why, in the person's words")

    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        icon = "task"
