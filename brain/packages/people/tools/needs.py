from base import Filed, HiresUsFor
from pkg import Field, Ref, Tool, arg, do
from ..models.company import Company
from ..models.needs import UserJob


class AddUserJob(Tool):
    """Name a job people hire us for, or would: a UserJob, filed in your own People (your account's records), so set_user_job can link a company to it.
    Find kind UserJob by name first: when one says the same job, use it and add nothing."""
    name = Field(max=80, required=True, note="the job, in a few words: Plan next week's bread orders")
    words = Field(max=300, required=True, note="what it means, in a line")
    steps = [do.create(as_="job", body={"kind": "UserJob", "name": arg.name, "words": arg.words}),
             do.link(Filed, frm="job", to={"$account": "people"})]


class SetUserJob(Tool):
    """Say which job a company hires us for, or would: link it to one of the jobs we name (find kind UserJob; none says it: add_user_job).
    This link is the one home of a company's job to be done: its page shows it as Job to be done. Only a job they said or a public
    page states, its source by note_about; an inferred one stays in a call's brief, marked (inferred). The company's job field holds
    only their own words for it, quoted; a code goes here, never there."""
    company = Ref(Company, required=True)
    job = Ref(UserJob, required=True)
    steps = [do.link(HiresUsFor, frm=arg.company, to=arg.job)]


class ClearUserJob(Tool):
    """Take a job off a company: it no longer hires us for that one."""
    company = Ref(Company, required=True)
    job = Ref(UserJob, required=True)
    steps = [do.unlink(HiresUsFor, frm=arg.company, to=arg.job)]
