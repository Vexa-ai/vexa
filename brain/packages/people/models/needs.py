from base import Named, TheGroup
from pkg import Access, Field


class UserJob(Named):
    """A job people hire us for, one record each, the brain's own data (never seeded by the package): a person adds one with
    add_user_job, and a Company is linked to it with HiresUsFor (set_user_job), so its page says the job in words, never a code."""
    name = Field(max=80, required=True, note="the job, in a few words: Plan next week's bread orders")
    words = Field(max=300, required=True, note="what it means, in a line")
    code = Field(max=8, note="a short code for it, when the group keeps one")

    access = Access(see=TheGroup, change=TheGroup)
