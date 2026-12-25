# jobs/models

The Types of agent work.

| File | Declares |
|---|---|
| `agent_job.py` | AgentJob: work a package asks an agent to do, About one record |
| `flows.py` | agent_job: its stages (waiting, claimed, done, failed, closed) and moves; each move is a tool named `<move>_agent_job` |
| `job_practice.py` | JobPractice: how one kind of agent job is done |
| `job_rule.py` | JobRule: one rule a person set for a job, or one the job proposed |
| `role.py` | Role: one role an agent session can take |
| `mcp_action.py` | McpAction: the entry points of one MCP task |
