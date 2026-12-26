"""Jobs · work an agent does, each job About a record and named by the practice it follows."""
from pkg import Field, Flow, Move, Node, Package, Param, Stage, StepTemplate, do


class JobFlow(Flow):
    """A job from waiting to done."""
    waiting = Stage("active", start=True)
    done = Stage("final")
    finish = Move(frm="waiting", to="done")


class AgentJob(Node):
    """One piece of work for an agent."""
    title = Field(max=200, required=True)
    role = Field(max=40, required=True)
    about = Field(max=40)
    how = Field(max=2000, required=True)
    call_id = Field(max=64)
    flow = JobFlow


class JobPractice(Node):
    """How a job is done: the text an agent follows."""
    job = Field(max=200, required=True)
    base = Field(max=4000, required=True)
    version = Field(max=20)
    last_change = Field(max=200)

    class Meta:
        strict = True


class MakeAgentJob(StepTemplate):
    """A waiting job that follows a practice, linked About the record it concerns."""
    title = Param()
    practice = Param()
    job = Param(default=title)
    role = Param(default="any")
    about = Param(default=None)
    fields = Param(default=None)
    more = Param(default="")
    in_ = Param(default=None)
    key = Param(default=None)
    handle = Param(default=None, tool=True)
    link = Param(default=None, tool=True)
    link_to = Param(default=about)
    steps = [do.create(as_=handle, in_=in_, key=key,
                       body={"kind": "AgentJob", "title": title, "role": role, "stage": "waiting", "about": about, **fields,
                             "how": f"Read the JobPractice whose job is {job} and do what it says, for the {practice} this Job is About.{more}"}),
             do.link(link, frm=handle, to=link_to)]


package = Package("Jobs", "1.0.0", uses={"Base": "^1.1"})
