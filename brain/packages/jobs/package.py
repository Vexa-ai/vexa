"""Jobs · how a package reaches an agent: an AgentJob is one unit of work About a record, with the role that takes it and how to do it.

A package that needs an agent makes an AgentJob (new_agent_job, or its own Automation that creates one); it never knows which
agent or which machine takes it. The MCP inbox is the one way a job gets done: any agent session
connected to the brain sees the waiting jobs it may claim, oldest first, in its inbox (the inbox tool, and the inbox block on every
tool reply), claims one (claim_agent_job: the first claim wins, as the core checks the rev and the stage it leaves), does it with the brain's tools and ends it
with finish_agent_job or fail_agent_job, saying what was done. A claim left past its stall (1 h) is stuck: the inbox lists it
with its claim time, and the session that reads it hands it back with release_agent_job ("Stuck since <time>: handed back") and
may then claim it. The package never fails a job, so no hand-back counts toward failing. An always-on runner is an optional
session like any other. Every move is a `moved` fact, so a Job's History says who took it, when, and what came of it.

The practices stay the person's through the core's lease guards (setup/guard_rules.py): a core without them installs this
package all the same, but does not hold an agent back from changing the rules it works by."""
from pkg import Package
from .models import flows, agent_job, job_practice, job_rule, role, mcp_action
from .views import agent_job, role, job_practice, job_rule, navigation
from .tools import new_agent_job, templates, inbox, followed
from .setup import groups, copy_practice, guard_rules

package = Package("Jobs", "1.16.7", uses={"Base": "^1.0", "Shell": "^3.0.0"}, files=["practices/*.md"], audience="everyone")
