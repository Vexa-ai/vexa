from pkg import Entry
from ..models.agent_job import AgentJob
from ..models.job_practice import JobPractice
from ..models.role import Role


class PracticesEntry(Entry):
    label = "Agent jobs"
    admin = True   # an agent or admin page: under More, in Agents and admin
    kind = JobPractice
    icon = "task"
    columns = ["job", "role", "version", "last_change"]
    view = {"about": "How each kind of agent job is done: Vexa's default and your rules. Steer one from your agent with steer_job.", "empty": "No agent jobs yet"}


class RolesEntry(Entry):
    label = "Agent roles"
    admin = True   # an agent or admin page: under More, in Agents and admin
    kind = Role
    icon = "task"
    columns = ["name", "about", "consumes"]
    view = {"about": "The roles an agent can take. Open one and copy its ref to your agent: it works that role's waiting jobs.", "empty": "No roles yet"}


class AgentJobsEntry(Entry):
    label = "Job runs"
    admin = True   # an agent or admin page: under More, in Agents and admin
    kind = AgentJob
    icon = "task"
    order = "stage"
    columns = ["stage", "title", "needs", "role", "next"]
    # over the list: how many are working, stuck and waiting, worked out on each visit, never stored; stuck is a
    # claimed job with no change in its stage's stall hours
    view = {"about": "Work handed to an agent: it claims a job, does it and marks it done.", "empty": "No jobs yet",
            "summary": {"stages": {"claimed": "working", "waiting": "waiting"}, "stuck": "stuck"}}
