# Jobs

How a package reaches an agent. An **AgentJob** is one unit of work About a record: what to do, the role that takes it and how.

| Folder | What it says |
| --- | --- |
| `models/` | what can exist: `AgentJob` and its stages, `JobPractice`, `JobRule`, `Role`, `McpAction` |
| `views/` | the pages of a job, a practice, a rule and a role, and their lists |
| `tools/` | ask for a job, work it, steer how it is done, read the inbox; `templates.py` is the one shape of a job other packages use |
| `practices/` | the instructions the jobs of this package follow, in plain text |
| `setup/` | the collection, the seeded practices and roles, and what every tool reply says is waiting |

A job waits until an agent session claims it; the first claim wins. The session reads the job's **practice** (the package's default
and the person's own rules, which win), says every 30 seconds what it is doing, and ends the job saying what it did.
Only a person's press or word puts a rule in use: an agent may propose one, never keep it.
